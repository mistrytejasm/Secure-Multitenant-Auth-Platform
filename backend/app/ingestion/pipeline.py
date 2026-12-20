"""Ingestion pipeline stages (run inside Celery workers).

Every stage follows the same reliability recipe::

    begin_stage   conditional UPDATE claims the document for this stage
                  (0 rows -> duplicate/stale message -> skip, return)
    do the work   idempotently, saving a checkpoint artifact
    finish_stage  ONE transaction: job row = succeeded + outbox event for the
                  next stage

Because the next stage is enqueued through the outbox in the same commit as
"this stage succeeded", a crash at any point leaves a state the system can
continue from: either the stage re-runs (it's idempotent) or the next
message is still in the outbox and will be relayed.

Checkpoints (object storage):
    v{n}/extracted.json   blocks from extraction    -> chunking can re-run without re-parsing
    v{n}/embeddings.npz   vectors + chunk ids       -> indexing can re-run without re-embedding

So a worker that crashes after embedding but before indexing does NOT pay
for the embeddings again on retry.
"""

import asyncio
import hashlib
import io
import json
import logging
import os
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.faults import maybe_fail
from app.core.metrics import chunks_created, document_processing_time, documents_completed, stage_duration
from app.core.resources import Resources
from app.core.retry import TokenUsage
from app.db.session import set_tenant_context
from app.ingestion import states
from app.ingestion.chunking import ChunkingConfig, chunk_document, coverage_ratio
from app.ingestion.extraction.base import ExtractedDocument, ExtractionError
from app.ingestion.extraction.dispatch import extract_file
from app.ingestion.extraction.ocr import OllamaVisionOcr, build_ocr_engine
from app.ingestion.file_types import SNIFF_BYTES, content_matches, file_type_for
from app.integrations.storage import artifact_key
from app.models.rag import Document, DocumentChunk, DocumentVersion, IngestionJob, KnowledgeBase
from app.rag import sparse
from app.rag.vector_store import PointIn
from app.services import outbox_service, quota_service, usage_service

logger = logging.getLogger(__name__)
CHUNK_NAMESPACE = uuid.UUID("6f1c2a54-3b1e-4f7e-9a51-6c2b0d1e8a77")
SCANNED_TEXT_THRESHOLD = 0.5  # fraction of pages without a text layer that routes a PDF to OCR workers


class PermanentError(Exception):
    """Do not retry: the input itself is bad (corrupt file, duplicate, quota)."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


@dataclass
class StageContext:
    document_id: uuid.UUID
    tenant_id: uuid.UUID
    version: int
    task_id: str | None = None
    enqueued_at: str | None = None


def _after(ctx: StageContext) -> str:
    """Dedup tag for the message that follows this stage run.

    Derived from the *triggering* message's ID (= outbox event ID = Celery task
    ID, stable across Celery retries and redeliveries). A duplicate delivery of
    the same message therefore produces the same next-stage key (deduplicated),
    while a deliberate re-run (retry endpoint, reconciliation) arrives with a new
    message ID and gets a fresh key - otherwise the outbox's unique constraint
    would silently drop the follow-up and strand the document.
    """
    return f"after:{ctx.task_id}" if ctx.task_id else ""


def chunk_id(document_id: uuid.UUID, version: int, ordinal: int, content_hash: str) -> uuid.UUID:
    """Deterministic chunk ID: same document + version + position + content -> same ID.

    This is what turns "worker processed the same message twice" into a no-op:
    the second run writes the same IDs, and upserts overwrite instead of
    inserting duplicates - in PostgreSQL *and* in Qdrant.
    """
    return uuid.uuid5(CHUNK_NAMESPACE, f"{document_id}:{version}:{ordinal}:{content_hash}")


def embed_text(filename: str, section_path: str | None, content: str) -> str:
    """Contextual header: the chunk is embedded with its document title and
    section path, so "12 days" in the *Sick Leave* section is findable by a
    question about sick leave even if the chunk itself never says "sick"."""
    header = f"Document: {filename}"
    if section_path:
        header += f"\nSection: {section_path}"
    return f"{header}\n\n{content}"


# --------------------------------------------------------------- stage control
async def begin_stage(db: AsyncSession, stage: str, ctx: StageContext) -> Document | None:
    """Atomically move the document into ``stage``; ``None`` means skip.

    Skips when: the document was deleted, a newer version superseded this
    message, or the document already moved past this stage (duplicate
    delivery). Commits.
    """
    await set_tenant_context(db, ctx.tenant_id)
    target, allowed = states.STAGE_ENTRY[stage]
    row = (
        await db.execute(
            update(Document)
            .where(
                Document.id == ctx.document_id,
                Document.tenant_id == ctx.tenant_id,
                Document.current_version == ctx.version,
                Document.deleted_at.is_(None),
                Document.status.in_(allowed),
            )
            .values(status=target, attempts=Document.attempts + 1, updated_at=datetime.now(UTC))
            .returning(Document.id)
        )
    ).first()
    if row is None:
        await db.rollback()
        return None
    now = datetime.now(UTC)
    await db.execute(
        insert(IngestionJob)
        .values(
            id=uuid.uuid4(),
            tenant_id=ctx.tenant_id,
            document_id=ctx.document_id,
            version=ctx.version,
            stage=stage,
            status="running",
            attempts=1,
            task_id=ctx.task_id,
            started_at=now,
            details={},
        )
        .on_conflict_do_update(
            index_elements=["document_id", "version", "stage"],
            set_={
                "status": "running",
                "attempts": IngestionJob.attempts + 1,
                "task_id": ctx.task_id,
                "started_at": now,
                "error": None,
            },
        )
    )
    await db.commit()
    return await db.get(Document, ctx.document_id, populate_existing=True)


async def finish_stage(
    db: AsyncSession,
    stage: str,
    ctx: StageContext,
    started: float,
    details: dict,
    next_stage: str | None = None,
    next_task: str | None = None,
    dedup_tag: str = "",
) -> None:
    """Mark the job succeeded and enqueue the next stage in one transaction. Commits.

    ``dedup_tag`` distinguishes a deliberate re-queue of a stage that already
    ran once (otherwise the outbox's unique ``dedup_key`` would drop it).
    """
    duration = int((time.perf_counter() - started) * 1000)
    await db.execute(
        update(IngestionJob)
        .where(
            IngestionJob.document_id == ctx.document_id,
            IngestionJob.version == ctx.version,
            IngestionJob.stage == stage,
        )
        .values(status="succeeded", finished_at=datetime.now(UTC), duration_ms=duration, details=details)
    )
    if next_stage:
        await outbox_service.enqueue(
            db,
            task_name=next_task or states.TASK_FOR_STAGE[next_stage],
            payload={
                "document_id": str(ctx.document_id),
                "tenant_id": str(ctx.tenant_id),
                "version": ctx.version,
            },
            dedup_key=outbox_service.stage_dedup_key(
                ctx.document_id, ctx.version, next_stage, dedup_tag or _after(ctx)
            ),
            tenant_id=ctx.tenant_id,
        )
    await db.commit()
    stage_duration.record(duration, {"stage": stage})


async def fail_document(db: AsyncSession, ctx: StageContext, stage: str, code: str, message: str) -> None:
    """Terminal failure: FAILED status + error recorded. Commits. Idempotent."""
    await db.rollback()
    await set_tenant_context(db, ctx.tenant_id)
    await db.execute(
        update(Document)
        .where(
            Document.id == ctx.document_id,
            Document.current_version == ctx.version,
            Document.deleted_at.is_(None),
        )
        .values(
            status=states.FAILED,
            error_code=code[:60],
            error_message=message[:2000],
            updated_at=datetime.now(UTC),
        )
    )
    await db.execute(
        update(IngestionJob)
        .where(
            IngestionJob.document_id == ctx.document_id,
            IngestionJob.version == ctx.version,
            IngestionJob.stage == stage,
        )
        .values(status="failed", error=message[:2000], finished_at=datetime.now(UTC))
    )
    await db.commit()
    documents_completed.add(1, {"result": "failed"})


async def record_retry(db: AsyncSession, ctx: StageContext, stage: str, message: str) -> None:
    await db.rollback()
    await set_tenant_context(db, ctx.tenant_id)
    await db.execute(
        update(IngestionJob)
        .where(
            IngestionJob.document_id == ctx.document_id,
            IngestionJob.version == ctx.version,
            IngestionJob.stage == stage,
        )
        .values(status="retrying", error=message[:2000])
    )
    await db.commit()


# --------------------------------------------------------------------- stages
def _download(res: Resources, key: str, suffix: str) -> str:
    fd, path = tempfile.mkstemp(suffix=suffix, prefix="rag-")
    os.close(fd)
    res.storage.download_to(key, path)
    return path


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _inspect_file(path: str, file_type: str) -> tuple[int, bytes, str, float]:
    """(size, first bytes, sha256, fraction of pages without text) - blocking."""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        head = fh.read(SNIFF_BYTES)
    scanned = _scanned_fraction(path) if file_type == "pdf" and size <= settings.MAX_UPLOAD_BYTES else 0.0
    return size, head, _sha256_file(path), scanned


def _scanned_fraction(path: str) -> float:
    import pymupdf

    from app.ingestion.extraction.pdf import PDF_LOCK

    with PDF_LOCK, pymupdf.open(path) as pdf:
        if pdf.needs_pass or pdf.page_count == 0:
            return 0.0
        sample = range(min(pdf.page_count, 30))
        empty = sum(
            1 for i in sample if len(pdf[i].get_text().strip()) < settings.OCR_MIN_TEXT_CHARS_PER_PAGE
        )
        return empty / len(sample)


async def validate_stage(db: AsyncSession, res: Resources, ctx: StageContext) -> None:
    """Re-verify the stored object (size, signature, SHA-256), detect duplicates,
    snapshot processing config into ``document_versions``, choose the extract queue."""
    started = time.perf_counter()
    doc = await begin_stage(db, "validate", ctx)
    if doc is None:
        return
    await maybe_fail("stage.validate", res.redis)
    kb = await db.get(KnowledgeBase, doc.knowledge_base_id)
    ft = file_type_for(doc.filename)
    path = await asyncio.to_thread(_download, res, doc.storage_key, f".{doc.file_type}")
    try:
        # File inspection is blocking (disk + hashing + PDF parsing): run it in a thread
        # so the event loop (heartbeats, other coroutines) is never stalled.
        size, head, digest, scanned = await asyncio.to_thread(_inspect_file, path, doc.file_type)
        if size > settings.MAX_UPLOAD_BYTES:
            raise PermanentError("File exceeds the maximum upload size.", "too_large")
        if ft is None or not content_matches(ft, head):
            raise PermanentError("File content does not match its type.", "bad_content")
        if doc.sha256 and doc.sha256 != digest:
            raise PermanentError(
                "Uploaded file does not match the declared SHA-256 checksum.", "checksum_mismatch"
            )
        ocr_route = ft.needs_ocr or scanned >= SCANNED_TEXT_THRESHOLD
    finally:
        os.unlink(path)

    try:
        async with db.begin_nested():
            doc.sha256 = digest
            await db.flush()
    except IntegrityError:
        dup = (
            await db.execute(
                select(Document.id).where(
                    Document.knowledge_base_id == doc.knowledge_base_id,
                    Document.sha256 == digest,
                    Document.deleted_at.is_(None),
                    Document.id != doc.id,
                )
            )
        ).scalar()
        raise PermanentError(f"Duplicate of document {dup} in this knowledge base.", "duplicate") from None

    await db.execute(
        insert(DocumentVersion)
        .values(
            id=uuid.uuid4(),
            tenant_id=ctx.tenant_id,
            document_id=doc.id,
            version=ctx.version,
            embedding_model=settings.EMBEDDING_MODEL,
            embedding_dimensions=settings.EMBEDDING_DIMENSIONS,
            chunk_strategy=kb.chunk_strategy,
            chunk_max_tokens=kb.chunk_max_tokens,
            chunk_overlap_tokens=kb.chunk_overlap_tokens,
            status="PROCESSING",
        )
        .on_conflict_do_nothing(index_elements=["document_id", "version"])
    )
    doc.size_bytes = size
    await finish_stage(
        db,
        "validate",
        ctx,
        started,
        {"sha256": digest, "ocr_route": ocr_route},
        next_stage="extract",
        next_task="ingest.extract_ocr" if ocr_route else "ingest.extract",
    )


async def extract_stage(db: AsyncSession, res: Resources, ctx: StageContext) -> None:
    """Parse the file into structured blocks and checkpoint them to storage."""
    started = time.perf_counter()
    doc = await begin_stage(db, "extract", ctx)
    if doc is None:
        return
    await maybe_fail("stage.extract", res.redis)
    path = await asyncio.to_thread(_download, res, doc.storage_key, f".{doc.file_type}")
    ocr = build_ocr_engine()
    try:
        try:
            # CPU-bound parsing/OCR runs in a thread; the loop stays responsive.
            extracted: ExtractedDocument = await asyncio.to_thread(extract_file, path, doc.file_type, ocr)
        except ExtractionError as exc:
            if exc.permanent:
                raise PermanentError(str(exc), exc.code) from None
            raise
    finally:
        os.unlink(path)

    key = artifact_key(ctx.tenant_id, doc.id, ctx.version, "extracted.json")
    await asyncio.to_thread(
        res.storage.put_bytes,
        key,
        json.dumps(extracted.to_dict(), ensure_ascii=False).encode("utf-8"),
        "application/json",
    )
    languages = extracted.metadata.get("languages", {})
    doc.page_count = extracted.page_count
    doc.ocr_pages = len(extracted.ocr_pages)
    doc.languages = languages
    doc.language = next(iter(languages), None)
    await db.execute(
        update(DocumentVersion)
        .where(DocumentVersion.document_id == doc.id, DocumentVersion.version == ctx.version)
        .values(extraction_key=key)
    )
    if isinstance(ocr, OllamaVisionOcr):
        for u in ocr.usage:
            await usage_service.record(
                db,
                tenant_id=ctx.tenant_id,
                operation="ocr_vision",
                document_id=doc.id,
                knowledge_base_id=doc.knowledge_base_id,
                usage=TokenUsage("ollama", ocr.model, u["input_tokens"], u["output_tokens"]),
            )
    await finish_stage(
        db,
        "extract",
        ctx,
        started,
        {
            "blocks": len(extracted.blocks),
            "chars": extracted.text_chars,
            "ocr_pages": extracted.ocr_pages,
            "warnings": extracted.warnings[:20],
            "normalization": extracted.metadata.get("normalization", {}),
        },
        next_stage="chunk",
    )


async def chunk_stage(db: AsyncSession, res: Resources, ctx: StageContext) -> None:
    """Chunk the checkpointed blocks with the version's config; upsert chunk rows."""
    started = time.perf_counter()
    doc = await begin_stage(db, "chunk", ctx)
    if doc is None:
        return
    await maybe_fail("stage.chunk", res.redis)
    version = (
        await db.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == doc.id, DocumentVersion.version == ctx.version
            )
        )
    ).scalar_one()
    raw = await asyncio.to_thread(res.storage.get_bytes, version.extraction_key)
    extracted = ExtractedDocument.from_dict(json.loads(raw))
    cfg = ChunkingConfig(version.chunk_strategy, version.chunk_max_tokens, version.chunk_overlap_tokens)
    if cfg.strategy == "semantic":
        raise PermanentError(
            "Semantic chunking is available for evaluation runs only.", "unsupported_strategy"
        )
    chunks = chunk_document(extracted, cfg)
    coverage = coverage_ratio(extracted, chunks)
    if not chunks:
        raise PermanentError("Document produced no chunks.", "empty_document")

    rows = []
    for c in chunks:
        content_hash = hashlib.sha256(c.content.encode("utf-8")).hexdigest()
        section = " > ".join(c.section_path) if c.section_path else None
        rows.append(
            {
                "id": chunk_id(doc.id, ctx.version, c.ordinal, content_hash),
                "tenant_id": ctx.tenant_id,
                "knowledge_base_id": doc.knowledge_base_id,
                "document_id": doc.id,
                "version": ctx.version,
                "ordinal": c.ordinal,
                "content": c.content,
                "content_hash": content_hash,
                "embed_text_hash": hashlib.sha256(
                    embed_text(doc.filename, section, c.content).encode()
                ).hexdigest(),
                "token_count": c.token_count,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "section_path": section,
                "block_types": c.block_types,
                "language": c.language,
                "parent_id": uuid.uuid5(CHUNK_NAMESPACE, f"{doc.id}:{ctx.version}:section:{section}"),
                "chunk_strategy": c.strategy,
                "embedding_model": settings.EMBEDDING_MODEL,
            }
        )
    # Re-running this stage replaces rows of this version (same IDs -> update).
    await db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.document_id == doc.id,
            DocumentChunk.version == ctx.version,
            DocumentChunk.id.not_in([r["id"] for r in rows]),
        )
    )
    for i in range(0, len(rows), 500):
        stmt = insert(DocumentChunk).values(rows[i : i + 500])
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    k: getattr(stmt.excluded, k)
                    for k in (
                        "content",
                        "token_count",
                        "page_start",
                        "page_end",
                        "section_path",
                        "block_types",
                        "language",
                    )
                },
            )
        )
    doc.chunk_count = len(rows)
    doc.coverage_ratio = coverage
    chunks_created.add(len(rows), {"strategy": cfg.strategy})
    await finish_stage(
        db,
        "chunk",
        ctx,
        started,
        {
            "chunks": len(rows),
            "coverage_ratio": coverage,
            "strategy": cfg.strategy,
            "tokens": sum(r["token_count"] for r in rows),
            "max_tokens": max(r["token_count"] for r in rows),
        },
        next_stage="embed",
    )


async def _load_chunks(db: AsyncSession, doc_id: uuid.UUID, version: int) -> list[DocumentChunk]:
    return list(
        (
            await db.execute(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc_id, DocumentChunk.version == version)
                .order_by(DocumentChunk.ordinal)
            )
        ).scalars()
    )


def _load_checkpoint(res: Resources, key: str | None, ids: list[str]) -> np.ndarray | None:
    if not key:
        return None
    try:
        data = np.load(io.BytesIO(res.storage.get_bytes(key)), allow_pickle=False)
    except Exception:
        return None
    if list(data["ids"]) != ids:
        return None
    return data["vectors"]


async def embed_stage(db: AsyncSession, res: Resources, ctx: StageContext) -> None:
    """Embed all chunks in batches (checkpointed), charging the token quota."""
    started = time.perf_counter()
    doc = await begin_stage(db, "embed", ctx)
    if doc is None:
        return
    await maybe_fail("stage.embed", res.redis)
    chunks = await _load_chunks(db, doc.id, ctx.version)
    version = (
        await db.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == doc.id, DocumentVersion.version == ctx.version
            )
        )
    ).scalar_one()
    ids = [str(c.id) for c in chunks]
    if await asyncio.to_thread(_load_checkpoint, res, version.embeddings_key, ids) is not None:
        await finish_stage(
            db, "embed", ctx, started, {"checkpoint": "reused", "chunks": len(chunks)}, next_stage="index"
        )
        return

    estimate = sum(c.token_count for c in chunks) + 20 * len(chunks)
    try:
        await quota_service.reserve(db, ctx.tenant_id, quota_service.TOKENS, estimate)
        await db.commit()
    except Exception as exc:
        if exc.__class__.__name__ == "QuotaExceededError":
            raise PermanentError("Monthly token quota exceeded.", "quota_exceeded") from None
        raise
    try:
        result = await res.embedder.embed(
            [embed_text(doc.filename, c.section_path, c.content) for c in chunks], operation="embed_document"
        )
        await maybe_fail("embed.call", res.redis)
    except BaseException:
        await quota_service.adjust(db, ctx.tenant_id, quota_service.TOKENS, -estimate)
        await db.commit()
        raise
    vectors = np.asarray(result.vectors, dtype=np.float32)
    buf = io.BytesIO()
    np.savez(buf, ids=np.asarray(ids), vectors=vectors)
    key = artifact_key(ctx.tenant_id, doc.id, ctx.version, "embeddings.npz")
    await asyncio.to_thread(res.storage.put_bytes, key, buf.getvalue())
    await set_tenant_context(db, ctx.tenant_id)
    version.embeddings_key = key
    await usage_service.record(
        db,
        tenant_id=ctx.tenant_id,
        operation="embed_document",
        usage=result.usage,
        document_id=doc.id,
        knowledge_base_id=doc.knowledge_base_id,
        count_against_quota=False,
    )
    await quota_service.adjust(db, ctx.tenant_id, quota_service.TOKENS, result.usage.total - estimate)
    await finish_stage(
        db,
        "embed",
        ctx,
        started,
        {
            "chunks": len(chunks),
            "input_tokens": result.usage.input_tokens,
            "model": result.usage.model,
            "dimensions": int(vectors.shape[1]),
        },
        next_stage="index",
    )


async def index_stage(db: AsyncSession, res: Resources, ctx: StageContext) -> None:
    """Upsert vectors to Qdrant, verify the count, then flip the served version."""
    started = time.perf_counter()
    doc = await begin_stage(db, "index", ctx)
    if doc is None:
        return
    await maybe_fail("stage.index", res.redis)
    chunks = await _load_chunks(db, doc.id, ctx.version)
    version = (
        await db.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == doc.id, DocumentVersion.version == ctx.version
            )
        )
    ).scalar_one()
    vectors = await asyncio.to_thread(
        _load_checkpoint, res, version.embeddings_key, [str(c.id) for c in chunks]
    )
    if vectors is None:
        # Checkpoint missing/stale: go back one stage instead of indexing garbage.
        await db.execute(update(Document).where(Document.id == doc.id).values(status=states.CHUNKING))
        await finish_stage(
            db,
            "index",
            ctx,
            started,
            {"requeued": "embed"},
            next_stage="embed",
            dedup_tag=f"redo{int(time.time())}",
        )
        return

    await res.store.ensure_collection()
    points = [
        PointIn(
            chunk_id=c.id,
            dense=vectors[i].tolist(),
            sparse=sparse.encode_document(embed_text(doc.filename, c.section_path, c.content)),
            payload={
                "tenant_id": str(ctx.tenant_id),
                "knowledge_base_id": str(doc.knowledge_base_id),
                "document_id": str(doc.id),
                "version": ctx.version,
                "ordinal": c.ordinal,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "section": c.section_path,
                "language": c.language,
                "file_type": doc.file_type,
                "embedding_model": version.embedding_model,
            },
        )
        for i, c in enumerate(chunks)
    ]
    t0 = time.perf_counter()
    await maybe_fail("qdrant.upsert", res.redis)
    await res.store.upsert(points)
    from app.core.metrics import vector_index_latency

    vector_index_latency.record((time.perf_counter() - t0) * 1000)
    stored = await res.store.count_document(ctx.tenant_id, doc.id, ctx.version)
    if stored != len(chunks):
        raise RuntimeError(f"Qdrant has {stored} points for {len(chunks)} chunks; will retry")
    # Points are in Qdrant but PostgreSQL doesn't know yet. A crash here leaves
    # the document INDEXING with indexed_version unchanged: searches keep using
    # the previous version (or nothing), the retry re-upserts the same IDs
    # (no duplicates) and then commits.
    await maybe_fail("index.after_upsert", res.redis)

    now = datetime.now(UTC)
    await set_tenant_context(db, ctx.tenant_id)
    await db.execute(
        update(DocumentChunk)
        .where(DocumentChunk.document_id == doc.id, DocumentChunk.version == ctx.version)
        .values(indexed_at=now)
    )
    await db.execute(update(DocumentVersion).where(DocumentVersion.id == version.id).values(status="INDEXED"))
    await db.execute(
        update(Document)
        .where(Document.id == doc.id, Document.current_version == ctx.version)
        .values(
            status=states.COMPLETED,
            indexed_version=ctx.version,
            completed_at=now,
            error_code=None,
            error_message=None,
        )
    )
    await finish_stage(db, "index", ctx, started, {"points": stored})
    documents_completed.add(1, {"result": "completed"})
    if doc.queued_at:
        document_processing_time.record((now - doc.queued_at).total_seconds() * 1000)

    # Old versions are now unreachable (indexed_version moved); remove them. Idempotent,
    # and reconciliation repeats it if this cleanup fails.
    if ctx.version > 1:
        await res.store.delete_other_versions(ctx.tenant_id, doc.id, ctx.version)
        await set_tenant_context(db, ctx.tenant_id)
        await db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_id == doc.id, DocumentChunk.version != ctx.version
            )
        )
        await db.commit()


STAGES = {
    "validate": validate_stage,
    "extract": extract_stage,
    "chunk": chunk_stage,
    "embed": embed_stage,
    "index": index_stage,
}


async def delete_document_data(
    db: AsyncSession, res: Resources, tenant_id: uuid.UUID, document_id: uuid.UUID
) -> None:
    """Physical cleanup after a soft delete. Every step is idempotent."""
    await set_tenant_context(db, tenant_id)
    await maybe_fail("delete.qdrant", res.redis)
    await res.store.delete_document(tenant_id, document_id)
    await res.storage.adelete_prefix(f"tenants/{tenant_id}/documents/{document_id}/")
    await db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.document_id == document_id, DocumentChunk.tenant_id == tenant_id
        )
    )
    await db.execute(
        update(Document)
        .where(
            Document.id == document_id, Document.tenant_id == tenant_id, Document.status == states.DELETING
        )
        .values(status=states.DELETED)
    )
    await db.commit()


def queue_wait_ms(enqueued_at: str | None) -> float | None:
    if not enqueued_at:
        return None
    try:
        return (datetime.now(UTC) - datetime.fromisoformat(enqueued_at)).total_seconds() * 1000
    except ValueError:
        return None
