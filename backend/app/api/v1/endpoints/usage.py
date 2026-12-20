"""Token usage and quotas.

* ``/usage/summary``                 tenant totals by operation, daily series, top documents
* ``/usage/documents/{id}``          tokens spent ingesting one document (embedding, OCR)
* ``/usage/queries/{query_id}``      tokens for one search/question (embedding, rerank, rewrite, answer)
* ``/usage/messages/{message_id}``   same, by assistant message
* ``/quotas``                        current usage vs limits

Per-query/message usage is visible to the user who asked, or to anyone with
``usage:read``.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_auth_context, require_permission
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models.rag import UsageRecord
from app.schemas.rag import QuotaSetIn
from app.services import document_service, kb_service, quota_service, usage_service

router = APIRouter(prefix="/usage", tags=["Usage & quotas"])
quota_router = APIRouter(tags=["Usage & quotas"])


@router.get("/summary")
async def usage_summary(
    days: int = Query(default=30, ge=1, le=365),
    ctx: AuthContext = Depends(require_permission("usage:read")),
    db: AsyncSession = Depends(get_db),
):
    return {
        **await usage_service.tenant_summary(db, ctx.tenant.id, days),
        "quotas": await quota_service.get_status(db, ctx.tenant.id),
    }


@router.get("/documents/{document_id}")
async def document_usage(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("documents:read")),
    db: AsyncSession = Depends(get_db),
):
    doc = await document_service.get_document(db, ctx, document_id, await kb_service.readable_kb_ids(db, ctx))
    return {
        "document_id": str(doc.id),
        "filename": doc.filename,
        "chunk_count": doc.chunk_count,
        **await usage_service.for_document(db, ctx.tenant.id, doc.id),
    }


async def _check_owner(db: AsyncSession, ctx: AuthContext, column, value: uuid.UUID) -> None:
    if ctx.has("usage:read"):
        return
    owner = (
        await db.execute(
            select(UsageRecord.user_id)
            .where(UsageRecord.tenant_id == ctx.tenant.id, column == value)
            .limit(1)
        )
    ).scalar()
    if ctx.user is None or owner != ctx.user.id:
        raise NotFoundError("Usage not found.")


@router.get("/queries/{query_id}")
async def query_usage(
    query_id: uuid.UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
):
    await _check_owner(db, ctx, UsageRecord.query_id, query_id)
    return {"query_id": str(query_id), **await usage_service.for_query(db, ctx.tenant.id, query_id)}


@router.get("/messages/{message_id}")
async def message_usage(
    message_id: uuid.UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
):
    await _check_owner(db, ctx, UsageRecord.message_id, message_id)
    return {"message_id": str(message_id), **await usage_service.for_message(db, ctx.tenant.id, message_id)}


@quota_router.get("/quotas")
async def get_quotas(
    ctx: AuthContext = Depends(require_permission("usage:read")),
    db: AsyncSession = Depends(get_db),
):
    status = await quota_service.get_status(db, ctx.tenant.id)
    await db.commit()  # get_status may create the counter rows
    return status


@quota_router.put("/quotas")
async def set_quota(
    body: QuotaSetIn,
    ctx: AuthContext = Depends(require_permission("settings:update", "usage:read")),
    db: AsyncSession = Depends(get_db),
):
    """Change a limit for this tenant (tenant admins; a platform operator
    would do this from billing in a real deployment)."""
    await quota_service.set_limit(db, ctx.tenant.id, body.metric, body.limit)
    status = await quota_service.get_status(db, ctx.tenant.id)
    await db.commit()
    return status
