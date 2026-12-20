"""Knowledge-base business rules and object-level authorization.

Authorization has two layers:
1. **Permission** (RBAC, checked by the endpoint dependency): e.g.
   ``knowledge_bases:read``.
2. **Object access** (here): *which* KBs. A restricted KB is invisible to a
   member who isn't on its member list - requesting it returns 404 (not 403),
   so its existence isn't revealed (prevents ID enumeration / BOLA probing).
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext
from app.core.config import settings
from app.core.exceptions import ConflictError, DomainError, NotFoundError
from app.models.rag import KnowledgeBase, KnowledgeBaseMember
from app.repositories import knowledge_bases as repo

MANAGE = "knowledge_bases:manage"


def _user_id(ctx: AuthContext) -> uuid.UUID | None:
    return ctx.user.id if ctx.user is not None else None


async def readable_kb_ids(db: AsyncSession, ctx: AuthContext) -> list[uuid.UUID]:
    """Every KB the caller may search. This list - computed from PostgreSQL -
    is what goes into the vector-search filter."""
    return await repo.visible_ids(db, ctx.tenant.id, _user_id(ctx), ctx.has(MANAGE))


async def get_readable(db: AsyncSession, ctx: AuthContext, kb_id: uuid.UUID) -> KnowledgeBase:
    kb = await repo.get(db, ctx.tenant.id, kb_id)
    if kb is None or kb.id not in await readable_kb_ids(db, ctx):
        raise NotFoundError("Knowledge base not found.")
    return kb


async def get_writable(db: AsyncSession, ctx: AuthContext, kb_id: uuid.UUID) -> KnowledgeBase:
    """KB the caller may upload into: readable, and (tenant-visible, creator,
    manager, or an ``editor`` member)."""
    kb = await get_readable(db, ctx, kb_id)
    uid = _user_id(ctx)
    if ctx.has(MANAGE) or kb.visibility == "tenant" or (uid and kb.created_by_user_id == uid):
        return kb
    if uid and await repo.member_access(db, kb.id, uid) == "editor":
        return kb
    raise NotFoundError("Knowledge base not found.")


async def resolve_search_scope(
    db: AsyncSession, ctx: AuthContext, requested: list[uuid.UUID] | None
) -> list[uuid.UUID]:
    """Intersect the KBs a request asked for with what the caller may read.

    Asking for a KB you can't read is an error (404) rather than a silent
    drop, so clients learn their request was wrong without learning whether
    the KB exists.
    """
    allowed = await readable_kb_ids(db, ctx)
    if not requested:
        return allowed
    allowed_set = set(allowed)
    for kb_id in requested:
        if kb_id not in allowed_set:
            raise NotFoundError("Knowledge base not found.")
    return list(dict.fromkeys(requested))


async def create(
    db: AsyncSession,
    ctx: AuthContext,
    *,
    name: str,
    description: str | None,
    visibility: str,
    chunk_strategy: str | None,
    chunk_max_tokens: int | None,
    chunk_overlap_tokens: int | None,
) -> KnowledgeBase:
    """Create a KB (does not commit)."""
    name = name.strip()
    if await repo.name_taken(db, ctx.tenant.id, name):
        raise ConflictError("A knowledge base with this name already exists.")
    max_tokens = chunk_max_tokens or settings.CHUNK_MAX_TOKENS
    overlap = settings.CHUNK_OVERLAP_TOKENS if chunk_overlap_tokens is None else chunk_overlap_tokens
    if overlap >= max_tokens:
        raise DomainError("Chunk overlap must be smaller than the chunk size.")
    kb = KnowledgeBase(
        tenant_id=ctx.tenant.id,
        name=name,
        description=description,
        visibility=visibility,
        chunk_strategy=chunk_strategy or settings.CHUNK_STRATEGY,
        chunk_max_tokens=max_tokens,
        chunk_overlap_tokens=overlap,
        embedding_model=settings.EMBEDDING_MODEL,
        created_by_user_id=_user_id(ctx),
    )
    db.add(kb)
    await db.flush()
    return kb


async def add_member(
    db: AsyncSession, ctx: AuthContext, kb: KnowledgeBase, user_id: uuid.UUID, access: str
) -> None:
    """Grant a user access to a restricted KB. The user must be an active
    member of the same tenant (checked via the membership table)."""
    from sqlalchemy import select

    from app.models.membership import TenantMembership

    is_member = (
        await db.execute(
            select(TenantMembership.id).where(
                TenantMembership.tenant_id == ctx.tenant.id,
                TenantMembership.user_id == user_id,
                TenantMembership.status == "active",
            )
        )
    ).first()
    if not is_member:
        raise NotFoundError("User is not a member of this organization.")
    existing = await repo.member_access(db, kb.id, user_id)
    if existing is None:
        db.add(
            KnowledgeBaseMember(
                tenant_id=ctx.tenant.id, knowledge_base_id=kb.id, user_id=user_id, access=access
            )
        )
    await db.flush()


def soft_delete(kb: KnowledgeBase) -> None:
    kb.deleted_at = datetime.now(UTC)
