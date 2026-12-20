"""Data access for knowledge bases. Every query is tenant-scoped explicitly
(in addition to PostgreSQL RLS), so a forgotten RLS context still can't leak."""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rag import Document, KnowledgeBase, KnowledgeBaseMember


async def get(db: AsyncSession, tenant_id: uuid.UUID, kb_id: uuid.UUID) -> KnowledgeBase | None:
    return (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == kb_id,
                KnowledgeBase.tenant_id == tenant_id,
                KnowledgeBase.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()


async def member_access(db: AsyncSession, kb_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    return (
        await db.execute(
            select(KnowledgeBaseMember.access).where(
                KnowledgeBaseMember.knowledge_base_id == kb_id, KnowledgeBaseMember.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def visible_ids(
    db: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID | None, see_all: bool
) -> list[uuid.UUID]:
    """IDs of live KBs the caller may read.

    ``see_all`` (holders of ``knowledge_bases:manage``) sees every KB. Others
    see tenant-visible KBs plus restricted ones they created or are members of.
    API keys (``user_id is None``) see only tenant-visible KBs.
    """
    stmt = select(KnowledgeBase.id).where(
        KnowledgeBase.tenant_id == tenant_id, KnowledgeBase.deleted_at.is_(None)
    )
    if not see_all:
        conditions = [KnowledgeBase.visibility == "tenant"]
        if user_id is not None:
            conditions.append(KnowledgeBase.created_by_user_id == user_id)
            conditions.append(
                KnowledgeBase.id.in_(
                    select(KnowledgeBaseMember.knowledge_base_id).where(
                        KnowledgeBaseMember.user_id == user_id
                    )
                )
            )
        stmt = stmt.where(or_(*conditions))
    return list((await db.execute(stmt)).scalars().all())


async def list_with_stats(db: AsyncSession, tenant_id: uuid.UUID, ids: list[uuid.UUID]) -> list[tuple]:
    """KBs with document counts by status group and total bytes."""
    if not ids:
        return []
    doc_stats = (
        select(
            Document.knowledge_base_id.label("kb_id"),
            func.count().label("documents"),
            func.count().filter(Document.status == "COMPLETED").label("completed"),
            func.count().filter(Document.status == "FAILED").label("failed"),
            func.coalesce(func.sum(Document.size_bytes), 0).label("bytes"),
            func.coalesce(func.sum(Document.chunk_count), 0).label("chunks"),
        )
        .where(Document.tenant_id == tenant_id, Document.deleted_at.is_(None))
        .group_by(Document.knowledge_base_id)
        .subquery()
    )
    return (
        await db.execute(
            select(KnowledgeBase, doc_stats)
            .outerjoin(doc_stats, doc_stats.c.kb_id == KnowledgeBase.id)
            .where(KnowledgeBase.id.in_(ids))
            .order_by(KnowledgeBase.created_at.desc())
        )
    ).all()


async def name_taken(db: AsyncSession, tenant_id: uuid.UUID, name: str) -> bool:
    return (
        await db.execute(
            select(KnowledgeBase.id).where(
                KnowledgeBase.tenant_id == tenant_id,
                func.lower(KnowledgeBase.name) == name.lower(),
                KnowledgeBase.deleted_at.is_(None),
            )
        )
    ).first() is not None
