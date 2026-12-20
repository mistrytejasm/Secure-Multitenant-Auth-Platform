"""Reconciliation: detect and repair inconsistencies between PostgreSQL,
object storage, RabbitMQ and Qdrant. Runs every 2 minutes (Celery beat).

Checks (each bounded to a batch so one run is always cheap):

1. **Stuck stages** - a document in a processing state whose ``updated_at``
   is older than ``STAGE_STUCK_AFTER_SECONDS`` and has no pending outbox
   event. The message was lost (e.g. broker data loss) or the worker died
   in a way that didn't redeliver. Re-enqueue the right stage.
2. **Abandoned uploads** - ``PENDING_UPLOAD`` older than 24 h: the browser
   never uploaded. Mark FAILED and release the reserved storage quota.
3. **Unfinished deletes** - ``DELETING`` older than 10 minutes: re-enqueue
   the cleanup task.
4. **Index drift** - for every completed document (recent ones each run,
   all others on a rolling cursor), the Qdrant point count of the served
   version must equal the number of PostgreSQL chunk rows of that version.
   If not, re-run the index stage (the embeddings checkpoint makes this free
   of model cost). Stale chunk rows of old versions are removed.
5. **Orphan points** - a rolling scroll through the Qdrant collection finds
   points whose document no longer exists / was deleted, or whose version is
   neither served nor in progress, and deletes them. This repairs every
   "Qdrant has data PostgreSQL doesn't know about" case: a crash between the
   Qdrant write and the PostgreSQL commit of an abandoned version, a delete
   that removed rows but not points, old versions left by a failed cleanup.

PostgreSQL is the source of truth throughout: Qdrant is a derived index that
can always be repaired (or fully rebuilt) from PostgreSQL chunk rows plus the
stored embedding checkpoints.

Rolling cursors live in Redis (``reconcile:*``), so each run does a bounded
amount of work and the whole collection is covered over successive runs.
"""

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.resources import Resources
from app.db.session import set_system_context
from app.ingestion import states
from app.models.rag import Document, DocumentChunk, IngestionJob
from app.services import outbox_service, quota_service

logger = logging.getLogger(__name__)
BATCH = 200
_STAGE_BY_STATUS = {
    states.QUEUED: "validate",
    states.VALIDATING: "validate",
    states.EXTRACTING: "extract",
    states.CHUNKING: "chunk",
    states.EMBEDDING: "embed",
    states.INDEXING: "index",
}


async def _next_stage(db: AsyncSession, doc: Document) -> str:
    """If the current stage's job already succeeded, the next stage is due."""
    stage = _STAGE_BY_STATUS[doc.status]
    status = (
        await db.execute(
            select(IngestionJob.status).where(
                IngestionJob.document_id == doc.id,
                IngestionJob.version == doc.current_version,
                IngestionJob.stage == stage,
            )
        )
    ).scalar()
    if status == "succeeded" and states.NEXT_STAGE.get(stage):
        return states.NEXT_STAGE[stage]
    return stage


async def run_reconciliation(db: AsyncSession, res: Resources) -> dict:
    await set_system_context(db)
    now = datetime.now(UTC)
    report = {
        "requeued": 0,
        "expired_uploads": 0,
        "deletes_requeued": 0,
        "index_repairs": 0,
        "orphan_documents_purged": 0,
        "stale_versions_purged": 0,
        "stale_chunk_rows_deleted": 0,
    }
    tag = f"reconcile{int(time.time())}"

    # 1. stuck stages
    stuck = (
        (
            await db.execute(
                select(Document)
                .where(
                    Document.status.in_(list(_STAGE_BY_STATUS)),
                    Document.deleted_at.is_(None),
                    Document.updated_at < now - timedelta(seconds=settings.STAGE_STUCK_AFTER_SECONDS),
                    text(
                        "NOT EXISTS (SELECT 1 FROM outbox_events o WHERE o.status = 'pending' "
                        "AND o.payload->>'document_id' = documents.id::text)"
                    ),
                )
                .limit(BATCH)
            )
        )
        .scalars()
        .all()
    )
    for doc in stuck:
        stage = await _next_stage(db, doc)
        task = states.TASK_FOR_STAGE[stage]
        await outbox_service.enqueue(
            db,
            task_name=task,
            payload={
                "document_id": str(doc.id),
                "tenant_id": str(doc.tenant_id),
                "version": doc.current_version,
            },
            dedup_key=outbox_service.stage_dedup_key(doc.id, doc.current_version, stage, tag),
            tenant_id=doc.tenant_id,
        )
        doc.updated_at = now
        report["requeued"] += 1

    # 2. abandoned uploads
    expired = (
        (
            await db.execute(
                select(Document)
                .where(
                    Document.status == states.PENDING_UPLOAD, Document.created_at < now - timedelta(hours=24)
                )
                .limit(BATCH)
            )
        )
        .scalars()
        .all()
    )
    for doc in expired:
        doc.status, doc.error_code, doc.error_message = (
            states.FAILED,
            "upload_expired",
            "The file was never uploaded.",
        )
        await quota_service.adjust(db, doc.tenant_id, quota_service.STORAGE, -doc.declared_size_bytes)
        report["expired_uploads"] += 1

    # 3. unfinished deletes
    deleting = (
        await db.execute(
            select(Document.id, Document.tenant_id)
            .where(Document.status == states.DELETING, Document.updated_at < now - timedelta(minutes=10))
            .limit(BATCH)
        )
    ).all()
    for doc_id, tenant_id in deleting:
        await outbox_service.enqueue(
            db,
            task_name="maintenance.delete_document",
            payload={"document_id": str(doc_id), "tenant_id": str(tenant_id)},
            dedup_key=f"doc:{doc_id}:delete:{tag}",
            tenant_id=tenant_id,
        )
        await db.execute(update(Document).where(Document.id == doc_id).values(updated_at=now))
        report["deletes_requeued"] += 1
    await db.commit()

    # 4. index drift: recent documents every run + a rolling cursor over all
    recent = (
        (
            await db.execute(
                select(Document)
                .where(Document.status == states.COMPLETED, Document.completed_at > now - timedelta(hours=1))
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    cursor = await _get_cursor(res, "reconcile:drift_cursor")
    stmt = (
        select(Document)
        .where(Document.status == states.COMPLETED)
        .order_by(Document.id)
        .limit(settings.RECONCILE_DRIFT_BATCH)
    )
    if cursor:
        stmt = stmt.where(Document.id > uuid.UUID(cursor))
    rolling = (await db.execute(stmt)).scalars().all()
    await _set_cursor(
        res,
        "reconcile:drift_cursor",
        str(rolling[-1].id) if len(rolling) == settings.RECONCILE_DRIFT_BATCH else None,
    )
    seen: set[uuid.UUID] = set()
    for doc in [*recent, *rolling]:
        if doc.id in seen:
            continue
        seen.add(doc.id)
        try:
            repaired = await _check_drift(db, res, doc, tag)
        except Exception as exc:
            logger.warning("Index drift check failed", extra={"error": type(exc).__name__})
            break
        report["index_repairs"] += int(repaired)
        deleted = await db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_id == doc.id,
                DocumentChunk.version.not_in(
                    [doc.current_version, doc.indexed_version or doc.current_version]
                ),
            )
        )
        report["stale_chunk_rows_deleted"] += deleted.rowcount or 0
    await db.commit()

    # 5. orphan Qdrant points (rolling scroll)
    try:
        purged_docs, purged_versions = await _sweep_orphans(db, res)
        report["orphan_documents_purged"] += purged_docs
        report["stale_versions_purged"] += purged_versions
    except Exception as exc:
        logger.warning("Orphan sweep failed", extra={"error": type(exc).__name__})
    if any(report.values()):
        logger.info("Reconciliation repaired state", extra=report)
    return report


async def _get_cursor(res: Resources, key: str) -> str | None:
    try:
        return await res.redis.get(key)
    except Exception:
        return None


async def _set_cursor(res: Resources, key: str, value: str | None) -> None:
    try:
        if value is None:
            await res.redis.delete(key)  # reached the end: next run starts over
        else:
            await res.redis.set(key, value, ex=86400)
    except Exception:  # noqa: S110  # nosec B110 - a lost cursor only restarts the sweep
        pass


async def _check_drift(db: AsyncSession, res: Resources, doc: Document, tag: str) -> bool:
    """Compare Qdrant points with PostgreSQL chunk rows for the served version.
    On mismatch, queue a re-index (idempotent upserts by deterministic ID)."""
    version = doc.indexed_version or doc.current_version
    rows = (
        await db.execute(
            select(func.count())
            .select_from(DocumentChunk)
            .where(DocumentChunk.document_id == doc.id, DocumentChunk.version == version)
        )
    ).scalar_one()
    points = await res.store.count_document(doc.tenant_id, doc.id, version)
    if points == rows:
        return False
    logger.warning("Index drift", extra={"document_id": str(doc.id), "points": points, "chunks": rows})
    doc.status = states.EMBEDDING  # the index stage may start from EMBEDDING
    await outbox_service.enqueue(
        db,
        task_name="ingest.index",
        payload={"document_id": str(doc.id), "tenant_id": str(doc.tenant_id), "version": doc.current_version},
        dedup_key=outbox_service.stage_dedup_key(doc.id, doc.current_version, "index", tag),
        tenant_id=doc.tenant_id,
    )
    return True


async def _sweep_orphans(db: AsyncSession, res: Resources) -> tuple[int, int]:
    """Scan one page of Qdrant and delete points PostgreSQL doesn't vouch for.

    A point is kept only if its document exists, is not deleted, and its
    version is the served (``indexed_version``) or in-progress
    (``current_version``) one.
    """
    offset = await _get_cursor(res, "reconcile:orphan_offset")
    payloads, next_offset = await res.store.scroll_page(offset, settings.RECONCILE_ORPHAN_PAGE_SIZE)
    await _set_cursor(res, "reconcile:orphan_offset", next_offset)
    by_doc: dict[tuple[str, str], set[int]] = {}
    for p in payloads:
        if p.get("document_id") and p.get("tenant_id"):
            by_doc.setdefault((p["tenant_id"], p["document_id"]), set()).add(int(p.get("version") or 0))
    if not by_doc:
        return 0, 0
    ids = [uuid.UUID(d) for _, d in by_doc]
    docs = {
        str(r.id): r
        for r in (
            await db.execute(
                select(
                    Document.id,
                    Document.tenant_id,
                    Document.deleted_at,
                    Document.status,
                    Document.current_version,
                    Document.indexed_version,
                ).where(Document.id.in_(ids))
            )
        ).all()
    }
    purged_docs = purged_versions = 0
    for (tenant_id, doc_id), versions in by_doc.items():
        d = docs.get(doc_id)
        if (
            d is None
            or str(d.tenant_id) != tenant_id
            or (d.deleted_at is not None and d.status != states.DELETING)
        ):
            await res.store.delete_document(uuid.UUID(tenant_id), uuid.UUID(doc_id))
            purged_docs += 1
            continue
        keep = {d.current_version, d.indexed_version}
        for v in versions - keep:
            await res.store.delete_version(uuid.UUID(tenant_id), uuid.UUID(doc_id), v)
            purged_versions += 1
    if purged_docs or purged_versions:
        logger.info("Orphan points purged", extra={"documents": purged_docs, "versions": purged_versions})
    return purged_docs, purged_versions
