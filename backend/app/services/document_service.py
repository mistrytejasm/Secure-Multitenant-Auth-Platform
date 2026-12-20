"""Document registration, upload completion, deletion and reprocessing.

Upload flow (the API never touches file bytes)::

    1. POST /knowledge-bases/{kb}/batches   -> validate metadata, reserve storage
       quota, create PENDING_UPLOAD documents, return presigned PUT URLs
    2. browser PUTs each file directly to MinIO/S3
    3. POST /batches/{id}/complete          -> HEAD each object (exists? size?),
       sniff magic bytes, then QUEUED + outbox "ingest.validate" in ONE transaction
    4. workers take it from there

Rejections are per file: one bad file doesn't fail a 2,000-file batch.
"""

import asyncio
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext
from app.core.config import settings
from app.core.exceptions import ConflictError, DomainError, NotFoundError, PayloadTooLargeError
from app.core.metrics import documents_registered
from app.ingestion import states
from app.ingestion.file_types import SNIFF_BYTES, content_matches, declared_type_ok, file_type_for
from app.integrations.storage import ObjectStorage, original_key
from app.models.rag import Document, IdempotencyRecord, IngestionBatch, KnowledgeBase
from app.services import outbox_service, quota_service

VERIFY_CONCURRENCY = 16  # parallel HEAD/range requests during completion


@dataclass
class FileSpec:
    client_ref: str
    filename: str
    size_bytes: int
    content_type: str
    sha256: str | None = None


# ------------------------------------------------------------------ idempotency
def request_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


async def idempotency_begin(db: AsyncSession, ctx: AuthContext, key: str, req_hash: str) -> dict | None:
    """Reserve an idempotency key or return the stored response for a replay.

    * new key          -> inserts a placeholder row, returns ``None`` (proceed)
    * same key + body  -> returns the stored response (replay, no new work)
    * same key, other body -> 409 (client bug: key reused for a different request)
    * same key, still running -> 409 (concurrent duplicate)
    """
    existing = (
        await db.execute(
            select(IdempotencyRecord).where(
                IdempotencyRecord.tenant_id == ctx.tenant.id,
                IdempotencyRecord.user_id == ctx.actor_id,
                IdempotencyRecord.key == key,
                IdempotencyRecord.expires_at > func.now(),
            )
        )
    ).scalar_one_or_none()
    if existing:
        if existing.request_hash != req_hash:
            raise ConflictError("Idempotency-Key was already used with a different request.")
        if existing.response_body is None:
            raise ConflictError("A request with this Idempotency-Key is still being processed.")
        return existing.response_body
    try:
        async with db.begin_nested():
            db.add(
                IdempotencyRecord(
                    tenant_id=ctx.tenant.id,
                    user_id=ctx.actor_id,
                    key=key,
                    request_hash=req_hash,
                    expires_at=datetime.now(UTC) + timedelta(hours=settings.IDEMPOTENCY_TTL_HOURS),
                )
            )
    except IntegrityError:
        raise ConflictError("A request with this Idempotency-Key is still being processed.") from None
    return None


async def idempotency_finish(
    db: AsyncSession, ctx: AuthContext, key: str, status_code: int, body: dict
) -> None:
    await db.execute(
        update(IdempotencyRecord)
        .where(
            IdempotencyRecord.tenant_id == ctx.tenant.id,
            IdempotencyRecord.user_id == ctx.actor_id,
            IdempotencyRecord.key == key,
        )
        .values(response_status=status_code, response_body=body)
    )


# ---------------------------------------------------------------- registration
def _validate_spec(spec: FileSpec) -> tuple[str | None, str | None]:
    """Return ``(file_type_key, error)``."""
    ft = file_type_for(spec.filename)
    if ft is None:
        return None, "Unsupported file type. Allowed: PDF, DOCX, TXT, Markdown, HTML, PNG, JPEG, TIFF, WebP."
    if not declared_type_ok(ft, spec.content_type):
        return None, f"Content type {spec.content_type!r} does not match a .{ft.key} file."
    if spec.size_bytes <= 0:
        return None, "File is empty."
    if spec.size_bytes > settings.MAX_UPLOAD_BYTES:
        return None, f"File exceeds the {settings.MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."
    if spec.sha256 and (
        len(spec.sha256) != 64 or any(c not in "0123456789abcdef" for c in spec.sha256.lower())
    ):
        return None, "sha256 must be 64 hex characters."
    return ft.key, None


async def create_batch(
    db: AsyncSession, ctx: AuthContext, kb: KnowledgeBase, files: list[FileSpec], storage: ObjectStorage
) -> dict:
    """Register documents and return upload instructions. Does not commit.

    Raises:
        PayloadTooLargeError: more than ``MAX_BATCH_FILES`` files.
        QuotaExceededError: accepted files would exceed the storage quota
            (all-or-nothing for the batch's accepted files).
    """
    if not files:
        raise DomainError("A batch needs at least one file.")
    if len(files) > settings.MAX_BATCH_FILES:
        raise PayloadTooLargeError(f"A batch can contain at most {settings.MAX_BATCH_FILES} files.")

    # Existing live documents in this KB with the same declared hash = duplicates.
    hashes = {f.sha256.lower() for f in files if f.sha256}
    existing = {}
    if hashes:
        rows = await db.execute(
            select(Document.sha256, Document.id).where(
                Document.knowledge_base_id == kb.id,
                Document.tenant_id == ctx.tenant.id,
                Document.sha256.in_(hashes),
                Document.deleted_at.is_(None),
            )
        )
        existing = dict(rows.all())

    batch = IngestionBatch(tenant_id=ctx.tenant.id, knowledge_base_id=kb.id, created_by_user_id=ctx.actor_id)
    db.add(batch)
    await db.flush()

    items, accepted, seen_in_batch = [], [], {}
    for spec in files:
        ft_key, error = _validate_spec(spec)
        if error:
            items.append(
                {
                    "client_ref": spec.client_ref,
                    "filename": spec.filename,
                    "status": "rejected",
                    "error": error,
                }
            )
            continue
        digest = spec.sha256.lower() if spec.sha256 else None
        if digest and (digest in existing or digest in seen_in_batch):
            items.append(
                {
                    "client_ref": spec.client_ref,
                    "filename": spec.filename,
                    "status": "duplicate",
                    "document_id": str(existing.get(digest) or seen_in_batch[digest]),
                }
            )
            continue
        doc_id = uuid.uuid4()
        if digest:
            seen_in_batch[digest] = doc_id
        accepted.append((spec, ft_key, digest, doc_id))

    total_bytes = sum(spec.size_bytes for spec, *_ in accepted)
    await quota_service.reserve(db, ctx.tenant.id, quota_service.STORAGE, total_bytes)

    for spec, ft_key, digest, doc_id in accepted:
        key = original_key(ctx.tenant.id, doc_id, spec.filename)
        db.add(
            Document(
                id=doc_id,
                tenant_id=ctx.tenant.id,
                knowledge_base_id=kb.id,
                batch_id=batch.id,
                uploaded_by_user_id=ctx.actor_id,
                filename=spec.filename[:255],
                file_type=ft_key,
                content_type=spec.content_type.split(";")[0].strip().lower(),
                declared_size_bytes=spec.size_bytes,
                sha256=digest,
                storage_key=key,
                status=states.PENDING_UPLOAD,
                embedding_model=kb.embedding_model,
            )
        )
        items.append(
            {
                "client_ref": spec.client_ref,
                "filename": spec.filename,
                "status": "upload_required",
                "document_id": str(doc_id),
                "upload": {
                    "method": "PUT",
                    "url": storage.presign_put(key, spec.content_type.split(";")[0].strip().lower()),
                    "headers": {"Content-Type": spec.content_type.split(";")[0].strip().lower()},
                    "expires_in": settings.PRESIGNED_URL_TTL_SECONDS,
                },
            }
        )
    batch.total_documents = len(accepted)
    try:
        await db.flush()
    except IntegrityError:
        raise ConflictError("A file in this batch was registered concurrently. Please retry.") from None
    documents_registered.add(len(accepted))
    return {
        "batch_id": str(batch.id),
        "knowledge_base_id": str(kb.id),
        "accepted": len(accepted),
        "rejected": sum(1 for i in items if i["status"] == "rejected"),
        "duplicates": sum(1 for i in items if i["status"] == "duplicate"),
        "items": items,
    }


# ------------------------------------------------------------------ completion
async def _verify_object(
    storage: ObjectStorage, doc: Document, sem: asyncio.Semaphore
) -> tuple[str, int | None]:
    """Return ``(outcome, actual_size)``; outcome in ok / missing / size_mismatch / bad_content."""
    async with sem:
        info = await storage.ahead(doc.storage_key)
        if info is None:
            return "missing", None
        if info.size != doc.declared_size_bytes or info.size > settings.MAX_UPLOAD_BYTES:
            return "size_mismatch", info.size
        head = await storage.aread_range(doc.storage_key, 0, min(SNIFF_BYTES, info.size) - 1)
    ft = file_type_for(doc.filename)
    if ft is None or not content_matches(ft, head):
        return "bad_content", info.size
    return "ok", info.size


async def complete_documents(
    db: AsyncSession, ctx: AuthContext, docs: list[Document], storage: ObjectStorage
) -> dict:
    """Verify uploaded objects and queue the valid ones. Does not commit.

    Documents not yet uploaded stay ``PENDING_UPLOAD`` (the client may call
    complete again). Verification failures become ``FAILED`` and their
    reserved storage is released. Safe to call repeatedly (idempotent):
    already-queued documents are reported, not re-queued.
    """
    sem = asyncio.Semaphore(VERIFY_CONCURRENCY)
    pending = [d for d in docs if d.status == states.PENDING_UPLOAD]
    outcomes = await asyncio.gather(*(_verify_object(storage, d, sem) for d in pending))
    result = {"queued": [], "not_uploaded": [], "failed": [], "already_processing": []}
    now = datetime.now(UTC)
    for doc, (outcome, size) in zip(pending, outcomes, strict=True):
        if outcome == "missing":
            result["not_uploaded"].append(str(doc.id))
            continue
        if outcome != "ok":
            message = {
                "size_mismatch": "Uploaded file size does not match the registered size.",
                "bad_content": "File content does not match its type (signature check failed).",
            }[outcome]
            doc.status, doc.error_code, doc.error_message = states.FAILED, outcome, message
            await quota_service.adjust(db, ctx.tenant.id, quota_service.STORAGE, -doc.declared_size_bytes)
            result["failed"].append({"document_id": str(doc.id), "error": message})
            continue
        doc.size_bytes = size
        doc.status = states.QUEUED
        doc.queued_at = now
        await outbox_service.enqueue(
            db,
            task_name=states.TASK_FOR_STAGE["validate"],
            payload={
                "document_id": str(doc.id),
                "tenant_id": str(doc.tenant_id),
                "version": doc.current_version,
            },
            dedup_key=outbox_service.stage_dedup_key(doc.id, doc.current_version, "validate"),
            tenant_id=doc.tenant_id,
        )
        result["queued"].append(str(doc.id))
    result["already_processing"] = [
        str(d.id)
        for d in docs
        if d.status != states.PENDING_UPLOAD
        and str(d.id) not in result["queued"]
        and not any(f["document_id"] == str(d.id) for f in result["failed"])
    ]
    await db.flush()
    return result


# -------------------------------------------------------------------- queries
async def get_document(
    db: AsyncSession, ctx: AuthContext, document_id: uuid.UUID, readable_kbs: list[uuid.UUID]
) -> Document:
    """Object-level authorization: the document must be in this tenant and in a
    KB the caller can read; otherwise 404 (existence is not revealed)."""
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.tenant_id == ctx.tenant.id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None or doc.knowledge_base_id not in set(readable_kbs):
        raise NotFoundError("Document not found.")
    return doc


async def batch_progress(db: AsyncSession, tenant_id: uuid.UUID, batch_id: uuid.UUID) -> dict:
    """Counts by status, derived at read time (never stored, so never stale)."""
    rows = (
        await db.execute(
            select(Document.status, func.count())
            .where(Document.batch_id == batch_id, Document.tenant_id == tenant_id)
            .group_by(Document.status)
        )
    ).all()
    counts = {status: n for status, n in rows}
    total = sum(counts.values())
    done = counts.get(states.COMPLETED, 0) + counts.get(states.FAILED, 0)
    return {
        "total": total,
        "by_status": counts,
        "completed": counts.get(states.COMPLETED, 0),
        "failed": counts.get(states.FAILED, 0),
        "in_progress": sum(counts.get(s, 0) for s in states.PROCESSING),
        "awaiting_upload": counts.get(states.PENDING_UPLOAD, 0),
        "percent": round(100 * done / total, 1) if total else 0.0,
        "finished": total > 0 and done == total,
    }


# ----------------------------------------------------------- delete/reprocess
async def delete_document(db: AsyncSession, doc: Document) -> None:
    """Soft-delete immediately (retrieval stops seeing it at once), release
    quota, and queue physical cleanup (Qdrant points, objects, chunk rows)."""
    if doc.status in (states.DELETING, states.DELETED):
        return
    doc.status = states.DELETING
    doc.deleted_at = datetime.now(UTC)
    await quota_service.adjust(
        db, doc.tenant_id, quota_service.STORAGE, -(doc.size_bytes or doc.declared_size_bytes)
    )
    await outbox_service.enqueue(
        db,
        task_name="maintenance.delete_document",
        payload={"document_id": str(doc.id), "tenant_id": str(doc.tenant_id)},
        dedup_key=f"doc:{doc.id}:delete",
        tenant_id=doc.tenant_id,
    )


async def reprocess_document(db: AsyncSession, doc: Document, reason: str) -> int:
    """Start a new processing version (e.g. new chunking/embedding config).

    The previous version keeps serving queries until the new one is fully
    indexed; then old points/rows are removed by the index stage.
    """
    if doc.status not in (states.COMPLETED, states.FAILED):
        raise ConflictError("Document is still processing.")
    doc.current_version += 1
    doc.status = states.QUEUED
    doc.error_code = doc.error_message = None
    doc.queued_at = datetime.now(UTC)
    await outbox_service.enqueue(
        db,
        task_name=states.TASK_FOR_STAGE["validate"],
        payload={
            "document_id": str(doc.id),
            "tenant_id": str(doc.tenant_id),
            "version": doc.current_version,
            "reason": reason,
        },
        dedup_key=outbox_service.stage_dedup_key(doc.id, doc.current_version, "validate"),
        tenant_id=doc.tenant_id,
    )
    return doc.current_version


# Failures worth retrying without changing anything: infrastructure gave up
# (retries exhausted, worker crashes) or the tenant has since raised its quota.
# Content failures (corrupt file, wrong type, duplicate) would fail again.
RETRYABLE_ERRORS = frozenset({"retries_exhausted", "poison_message", "quota_exceeded"})


async def retry_document(db: AsyncSession, doc: Document, *, force: bool = False) -> str:
    """Resume a FAILED document at the stage that failed (same version).

    Unlike :func:`reprocess_document` this does not start a new version:
    completed stages and their checkpoints (extracted.json, embeddings.npz)
    are reused, so a document whose Qdrant write failed is not re-embedded.
    Returns the stage that was re-queued. Does not commit.
    """
    if doc.status != states.FAILED:
        raise ConflictError("Only failed documents can be retried.")
    if not force and doc.error_code not in RETRYABLE_ERRORS:
        raise ConflictError(
            f"This failure ({doc.error_code}) is not retryable; fix the file and upload it again."
        )
    from app.models.rag import IngestionJob

    stage = (
        await db.execute(
            select(IngestionJob.stage).where(
                IngestionJob.document_id == doc.id,
                IngestionJob.version == doc.current_version,
                IngestionJob.status == "failed",
            )
        )
    ).scalar() or "validate"
    await db.execute(
        update(IngestionJob)
        .where(
            IngestionJob.document_id == doc.id,
            IngestionJob.version == doc.current_version,
            IngestionJob.stage == stage,
        )
        .values(status="queued", attempts=0, error=None)
    )
    # The stage's own status is always in its allowed entry set (re-entry = retry).
    doc.status = states.STAGE_ENTRY[stage][0]
    doc.error_code = doc.error_message = None
    doc.attempts = 0
    task = "ingest.extract_ocr" if stage == "extract" and doc.ocr_pages else states.TASK_FOR_STAGE[stage]
    await outbox_service.enqueue(
        db,
        task_name=task,
        payload={"document_id": str(doc.id), "tenant_id": str(doc.tenant_id), "version": doc.current_version},
        dedup_key=outbox_service.stage_dedup_key(
            doc.id, doc.current_version, stage, f"retry{uuid.uuid4().hex[:8]}"
        ),
        tenant_id=doc.tenant_id,
    )
    return stage
