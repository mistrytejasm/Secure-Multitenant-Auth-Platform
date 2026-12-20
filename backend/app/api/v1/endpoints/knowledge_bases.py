"""Knowledge bases, upload batches and documents.

Every route authenticates through the existing auth platform
(``require_permission``), which pins the DB session to the caller's tenant;
object access (which KB / document) is then checked in the services, and
unknown or inaccessible objects return 404.
"""

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, require_permission
from app.core.exceptions import DomainError, NotFoundError
from app.core.resources import Resources
from app.db.session import get_db
from app.models.rag import Document, DocumentChunk, IngestionBatch, IngestionJob, KnowledgeBaseMember
from app.models.user import User
from app.ratelimit.policies import enforce
from app.repositories import knowledge_bases as kb_repo
from app.schemas.rag import (
    BatchComplete,
    BatchCreate,
    DocumentList,
    DocumentOut,
    KnowledgeBaseCreate,
    KnowledgeBaseMemberIn,
    KnowledgeBaseOut,
    ReprocessIn,
)
from app.services import document_service, kb_service
from app.services.audit_service import RequestMeta, record_audit_event
from app.services.document_service import FileSpec

router = APIRouter(tags=["Knowledge bases & documents"])


def get_resources(request: Request) -> Resources:
    res = getattr(request.app.state, "resources", None)
    if res is None:
        raise DomainError("Service is starting.", status_code=503)
    return res


def _kb_out(row) -> KnowledgeBaseOut:
    kb = row[0]
    out = KnowledgeBaseOut.model_validate(kb)
    out.document_count = row.documents or 0
    out.completed_count = row.completed or 0
    out.total_bytes = int(row.bytes or 0)
    return out


# ------------------------------------------------------------ knowledge bases
@router.get("/knowledge-bases", response_model=list[KnowledgeBaseOut])
async def list_knowledge_bases(
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(require_permission("knowledge_bases:read")),
    db: AsyncSession = Depends(get_db),
):
    await enforce("api", request, response, ctx)
    ids = await kb_service.readable_kb_ids(db, ctx)
    return [_kb_out(r) for r in await kb_repo.list_with_stats(db, ctx.tenant.id, ids)]


@router.post("/knowledge-bases", response_model=KnowledgeBaseOut, status_code=status.HTTP_201_CREATED)
async def create_knowledge_base(
    body: KnowledgeBaseCreate,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(require_permission("knowledge_bases:create")),
    db: AsyncSession = Depends(get_db),
):
    await enforce("api", request, response, ctx)
    kb = await kb_service.create(
        db,
        ctx,
        name=body.name,
        description=body.description,
        visibility=body.visibility,
        chunk_strategy=body.chunk_strategy,
        chunk_max_tokens=body.chunk_max_tokens,
        chunk_overlap_tokens=body.chunk_overlap_tokens,
    )
    await record_audit_event(
        db,
        "kb.created",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"knowledge_base_id": str(kb.id), "visibility": kb.visibility},
    )
    await db.commit()
    await db.refresh(kb)
    return KnowledgeBaseOut.model_validate(kb)


@router.get("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseOut)
async def get_knowledge_base(
    kb_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("knowledge_bases:read")),
    db: AsyncSession = Depends(get_db),
):
    kb = await kb_service.get_readable(db, ctx, kb_id)
    rows = await kb_repo.list_with_stats(db, ctx.tenant.id, [kb.id])
    return _kb_out(rows[0])


@router.delete("/knowledge-bases/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_base(
    kb_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("knowledge_bases:manage")),
    db: AsyncSession = Depends(get_db),
):
    kb = await kb_service.get_readable(db, ctx, kb_id)
    docs = (
        (
            await db.execute(
                select(Document).where(Document.knowledge_base_id == kb.id, Document.deleted_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    for doc in docs:
        await document_service.delete_document(db, doc)
    kb_service.soft_delete(kb)
    await record_audit_event(
        db,
        "kb.deleted",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"knowledge_base_id": str(kb.id), "documents": len(docs)},
    )
    await db.commit()


@router.post("/knowledge-bases/{kb_id}/members", status_code=status.HTTP_204_NO_CONTENT)
async def add_knowledge_base_member(
    kb_id: uuid.UUID,
    body: KnowledgeBaseMemberIn,
    request: Request,
    ctx: AuthContext = Depends(require_permission("knowledge_bases:manage")),
    db: AsyncSession = Depends(get_db),
):
    kb = await kb_service.get_readable(db, ctx, kb_id)
    await kb_service.add_member(db, ctx, kb, body.user_id, body.access)
    await record_audit_event(
        db,
        "kb.member_added",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"knowledge_base_id": str(kb.id), "member_user_id": str(body.user_id), "access": body.access},
    )
    await db.commit()


@router.get("/knowledge-bases/{kb_id}/members")
async def list_knowledge_base_members(
    kb_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("knowledge_bases:manage")),
    db: AsyncSession = Depends(get_db),
):
    """Users explicitly granted access to this KB (meaningful for ``restricted`` KBs)."""
    kb = await kb_service.get_readable(db, ctx, kb_id)
    rows = (
        await db.execute(
            select(KnowledgeBaseMember, User.name, User.email)
            .join(User, User.id == KnowledgeBaseMember.user_id)
            .where(
                KnowledgeBaseMember.knowledge_base_id == kb.id,
                KnowledgeBaseMember.tenant_id == ctx.tenant.id,
            )
            .order_by(User.name)
        )
    ).all()
    return [
        {
            "user_id": str(m.user_id),
            "name": name,
            "email": email,
            "access": m.access,
            "granted_at": m.created_at,
        }
        for m, name, email in rows
    ]


@router.delete("/knowledge-bases/{kb_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_knowledge_base_member(
    kb_id: uuid.UUID,
    user_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("knowledge_bases:manage")),
    db: AsyncSession = Depends(get_db),
):
    kb = await kb_service.get_readable(db, ctx, kb_id)
    member = (
        await db.execute(
            select(KnowledgeBaseMember).where(
                KnowledgeBaseMember.knowledge_base_id == kb.id,
                KnowledgeBaseMember.user_id == user_id,
                KnowledgeBaseMember.tenant_id == ctx.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise NotFoundError("Member not found.")
    await db.delete(member)
    await record_audit_event(
        db,
        "kb.member_removed",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"knowledge_base_id": str(kb.id), "member_user_id": str(user_id)},
    )
    await db.commit()


# -------------------------------------------------------------------- batches
@router.post("/knowledge-bases/{kb_id}/batches", status_code=status.HTTP_201_CREATED)
async def create_batch(
    kb_id: uuid.UUID,
    body: BatchCreate,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=100),
    ctx: AuthContext = Depends(require_permission("documents:upload")),
    db: AsyncSession = Depends(get_db),
    res: Resources = Depends(get_resources),
):
    """Register up to ``MAX_BATCH_FILES`` files and get presigned upload URLs.

    Send an ``Idempotency-Key`` header: retrying the same request (e.g. after
    a network timeout) returns the original response instead of registering
    the files twice. Presigned URLs in a replayed response may have expired;
    call ``POST /batches/{id}/upload-urls`` to refresh them.
    """
    await enforce("batch", request, response, ctx)
    kb = await kb_service.get_writable(db, ctx, kb_id)
    if idempotency_key:
        if ctx.user is None:
            raise DomainError("Idempotency keys require a user session.", status_code=400)
        replay = await document_service.idempotency_begin(
            db,
            ctx,
            idempotency_key,
            document_service.request_hash({"kb": str(kb_id), **body.model_dump(mode="json")}),
        )
        if replay is not None:
            response.headers["Idempotent-Replay"] = "true"
            return replay
    result = await document_service.create_batch(
        db, ctx, kb, [FileSpec(**f.model_dump()) for f in body.files], res.storage
    )
    if idempotency_key:
        await document_service.idempotency_finish(db, ctx, idempotency_key, 201, result)
    await record_audit_event(
        db,
        "documents.batch_registered",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={
            "batch_id": result["batch_id"],
            "accepted": result["accepted"],
            "rejected": result["rejected"],
        },
    )
    await db.commit()
    return result


async def _get_batch(db: AsyncSession, ctx: AuthContext, batch_id: uuid.UUID) -> IngestionBatch:
    batch = (
        await db.execute(
            select(IngestionBatch).where(
                IngestionBatch.id == batch_id, IngestionBatch.tenant_id == ctx.tenant.id
            )
        )
    ).scalar_one_or_none()
    if batch is None:
        raise NotFoundError("Batch not found.")
    await kb_service.get_readable(db, ctx, batch.knowledge_base_id)
    return batch


@router.post("/batches/{batch_id}/upload-urls")
async def refresh_upload_urls(
    batch_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("documents:upload")),
    db: AsyncSession = Depends(get_db),
    res: Resources = Depends(get_resources),
):
    """New presigned URLs for documents in the batch that are still awaiting upload."""
    batch = await _get_batch(db, ctx, batch_id)
    await kb_service.get_writable(db, ctx, batch.knowledge_base_id)
    docs = (
        (
            await db.execute(
                select(Document).where(Document.batch_id == batch.id, Document.status == "PENDING_UPLOAD")
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "document_id": str(d.id),
                "filename": d.filename,
                "upload": {
                    "method": "PUT",
                    "url": res.storage.presign_put(d.storage_key, d.content_type),
                    "headers": {"Content-Type": d.content_type},
                },
            }
            for d in docs
        ]
    }


@router.post("/batches/{batch_id}/complete")
async def complete_batch(
    batch_id: uuid.UUID,
    request: Request,
    response: Response,
    body: BatchComplete | None = None,
    ctx: AuthContext = Depends(require_permission("documents:upload")),
    db: AsyncSession = Depends(get_db),
    res: Resources = Depends(get_resources),
):
    """Verify uploaded objects (exist, size, file signature) and queue them for processing."""
    await enforce("upload", request, response, ctx)
    batch = await _get_batch(db, ctx, batch_id)
    await kb_service.get_writable(db, ctx, batch.knowledge_base_id)
    stmt = select(Document).where(Document.batch_id == batch.id, Document.deleted_at.is_(None))
    if body and body.document_ids:
        stmt = stmt.where(Document.id.in_(body.document_ids))
    docs = list((await db.execute(stmt.with_for_update())).scalars().all())
    result = await document_service.complete_documents(db, ctx, docs, res.storage)
    await db.commit()
    return result


@router.get("/batches/{batch_id}")
async def get_batch(
    batch_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("documents:read")),
    db: AsyncSession = Depends(get_db),
):
    batch = await _get_batch(db, ctx, batch_id)
    return {
        "id": str(batch.id),
        "knowledge_base_id": str(batch.knowledge_base_id),
        "created_at": batch.created_at,
        **await document_service.batch_progress(db, ctx.tenant.id, batch.id),
    }


# ------------------------------------------------------------------ documents
@router.get("/knowledge-bases/{kb_id}/documents", response_model=DocumentList)
async def list_documents(
    kb_id: uuid.UUID,
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_permission("documents:read")),
    db: AsyncSession = Depends(get_db),
):
    kb = await kb_service.get_readable(db, ctx, kb_id)
    conds = [
        Document.knowledge_base_id == kb.id,
        Document.tenant_id == ctx.tenant.id,
        Document.deleted_at.is_(None),
    ]
    if status_filter:
        conds.append(Document.status == status_filter.upper())
    if q:
        conds.append(or_(Document.filename.ilike(f"%{q.replace('%', r'\%').replace('_', r'\_')}%")))
    total = (await db.execute(select(func.count()).select_from(Document).where(*conds))).scalar_one()
    rows = (
        (
            await db.execute(
                select(Document)
                .where(*conds)
                .order_by(Document.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return DocumentList(
        items=[DocumentOut.model_validate(d) for d in rows], total=total, limit=limit, offset=offset
    )


async def _readable_document(db: AsyncSession, ctx: AuthContext, document_id: uuid.UUID) -> Document:
    return await document_service.get_document(
        db, ctx, document_id, await kb_service.readable_kb_ids(db, ctx)
    )


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("documents:read")),
    db: AsyncSession = Depends(get_db),
):
    return DocumentOut.model_validate(await _readable_document(db, ctx, document_id))


@router.get("/documents/{document_id}/jobs")
async def get_document_jobs(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("documents:read")),
    db: AsyncSession = Depends(get_db),
):
    """Per-stage processing history: status, attempts, duration, details, errors."""
    doc = await _readable_document(db, ctx, document_id)
    jobs = (
        (
            await db.execute(
                select(IngestionJob)
                .where(IngestionJob.document_id == doc.id)
                .order_by(IngestionJob.version, IngestionJob.started_at)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "version": j.version,
            "stage": j.stage,
            "status": j.status,
            "attempts": j.attempts,
            "duration_ms": j.duration_ms,
            "started_at": j.started_at,
            "finished_at": j.finished_at,
            "error": j.error,
            "details": j.details,
        }
        for j in jobs
    ]


@router.get("/documents/{document_id}/chunks")
async def get_document_chunks(
    document_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_permission("documents:read")),
    db: AsyncSession = Depends(get_db),
):
    """Chunks of the served version, in document order (for inspection/debugging)."""
    doc = await _readable_document(db, ctx, document_id)
    version = doc.indexed_version or doc.current_version
    rows = (
        (
            await db.execute(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc.id, DocumentChunk.version == version)
                .order_by(DocumentChunk.ordinal)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return {
        "version": version,
        "items": [
            {
                "id": str(c.id),
                "ordinal": c.ordinal,
                "content": c.content,
                "token_count": c.token_count,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "section": c.section_path,
                "block_types": c.block_types,
                "language": c.language,
                "strategy": c.chunk_strategy,
            }
            for c in rows
        ],
    }


@router.get("/documents/{document_id}/download")
async def download_document(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("documents:read")),
    db: AsyncSession = Depends(get_db),
    res: Resources = Depends(get_resources),
):
    """Short-lived presigned GET URL for the original file."""
    doc = await _readable_document(db, ctx, document_id)
    if doc.status == "PENDING_UPLOAD":
        raise NotFoundError("Document has not been uploaded yet.")
    return {"url": res.storage.presign_get(doc.storage_key, doc.filename), "expires_in": 300}


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("documents:delete")),
    db: AsyncSession = Depends(get_db),
):
    doc = await _readable_document(db, ctx, document_id)
    await kb_service.get_writable(db, ctx, doc.knowledge_base_id)
    await document_service.delete_document(db, doc)
    await record_audit_event(
        db,
        "document.deleted",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"document_id": str(doc.id)},
    )
    await db.commit()


@router.post("/documents/{document_id}/reprocess", status_code=status.HTTP_202_ACCEPTED)
async def reprocess_document(
    document_id: uuid.UUID,
    body: ReprocessIn,
    ctx: AuthContext = Depends(require_permission("documents:upload")),
    db: AsyncSession = Depends(get_db),
):
    doc = await _readable_document(db, ctx, document_id)
    await kb_service.get_writable(db, ctx, doc.knowledge_base_id)
    version = await document_service.reprocess_document(db, doc, body.reason)
    await db.commit()
    return {"document_id": str(doc.id), "version": version, "status": doc.status}


@router.post("/documents/{document_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_document(
    document_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("documents:upload")),
    db: AsyncSession = Depends(get_db),
):
    """Resume a failed document at the stage that failed (infrastructure
    failures only; checkpoints are reused, nothing is re-embedded needlessly)."""
    doc = await _readable_document(db, ctx, document_id)
    await kb_service.get_writable(db, ctx, doc.knowledge_base_id)
    stage = await document_service.retry_document(db, doc)
    await record_audit_event(
        db,
        "document.retried",
        user_id=ctx.actor_id,
        tenant_id=ctx.tenant.id,
        meta=RequestMeta.from_request(request),
        details={"document_id": str(doc.id), "stage": stage},
    )
    await db.commit()
    return {"document_id": str(doc.id), "stage": stage, "status": doc.status}
