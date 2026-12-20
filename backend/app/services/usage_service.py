"""Token usage accounting.

Every model call (embedding, rerank, query rewrite, answer, vision OCR) is
written to ``usage_records`` with links to *what it was for*:

* ingestion -> ``document_id`` (+ knowledge base)
* search/chat -> ``query_id`` (one per user question), ``conversation_id``,
  ``message_id``

So "how many tokens did document X cost to index?" and "how many tokens did
this one question use, split by step?" are plain SQL aggregations - exposed
by ``GET /api/v1/usage/...``.

Usage also feeds the monthly token quota (``quota_service``).
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_ctx
from app.core.retry import TokenUsage
from app.llm.providers import cost_usd
from app.models.rag import Document, UsageRecord
from app.services import quota_service


async def record(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    usage: TokenUsage,
    operation: str,
    user_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    knowledge_base_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
    query_id: uuid.UUID | None = None,
    count_against_quota: bool = True,
) -> UsageRecord | None:
    """Add one usage row (and quota usage) to the session. Does not commit.

    Zero-token calls (cache hits) are skipped.
    """
    if usage.total == 0:
        return None
    row = UsageRecord(
        tenant_id=tenant_id,
        user_id=user_id,
        operation=operation,
        provider=usage.provider,
        model=usage.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=cost_usd(usage),
        latency_ms=usage.latency_ms,
        document_id=document_id,
        knowledge_base_id=knowledge_base_id,
        conversation_id=conversation_id,
        message_id=message_id,
        query_id=query_id,
        request_id=request_id_ctx.get() if request_id_ctx.get() != "-" else None,
    )
    db.add(row)
    if count_against_quota:
        await quota_service.adjust(db, tenant_id, quota_service.TOKENS, usage.total)
    return row


def _breakdown(rows) -> dict:
    by_op: dict[str, dict] = {}
    totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost_usd": 0.0, "calls": 0}
    for op, provider, model, inp, out, cost, calls in rows:
        entry = by_op.setdefault(op, {"input_tokens": 0, "output_tokens": 0, "calls": 0, "models": []})
        entry["input_tokens"] += int(inp or 0)
        entry["output_tokens"] += int(out or 0)
        entry["calls"] += int(calls)
        entry["models"].append(f"{provider}:{model}")
        totals["input_tokens"] += int(inp or 0)
        totals["output_tokens"] += int(out or 0)
        totals["cost_usd"] += float(cost or 0)
        totals["calls"] += int(calls)
    totals["total_tokens"] = totals["input_tokens"] + totals["output_tokens"]
    totals["cost_usd"] = round(totals["cost_usd"], 6)
    return {"totals": totals, "by_operation": by_op}


def _agg_query(*conditions):
    return (
        select(
            UsageRecord.operation,
            UsageRecord.provider,
            UsageRecord.model,
            func.sum(UsageRecord.input_tokens),
            func.sum(UsageRecord.output_tokens),
            func.sum(UsageRecord.cost_usd),
            func.count(),
        )
        .where(*conditions)
        .group_by(UsageRecord.operation, UsageRecord.provider, UsageRecord.model)
    )


async def for_document(db: AsyncSession, tenant_id: uuid.UUID, document_id: uuid.UUID) -> dict:
    rows = (
        await db.execute(
            _agg_query(UsageRecord.tenant_id == tenant_id, UsageRecord.document_id == document_id)
        )
    ).all()
    return _breakdown(rows)


async def for_query(db: AsyncSession, tenant_id: uuid.UUID, query_id: uuid.UUID) -> dict:
    rows = (
        await db.execute(_agg_query(UsageRecord.tenant_id == tenant_id, UsageRecord.query_id == query_id))
    ).all()
    return _breakdown(rows)


async def for_message(db: AsyncSession, tenant_id: uuid.UUID, message_id: uuid.UUID) -> dict:
    rows = (
        await db.execute(_agg_query(UsageRecord.tenant_id == tenant_id, UsageRecord.message_id == message_id))
    ).all()
    return _breakdown(rows)


async def tenant_summary(db: AsyncSession, tenant_id: uuid.UUID, days: int = 30) -> dict:
    """Totals by operation for the last ``days`` + daily series + top documents."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await db.execute(_agg_query(UsageRecord.tenant_id == tenant_id, UsageRecord.created_at >= since))
    ).all()
    daily = (
        await db.execute(
            select(
                func.date_trunc("day", UsageRecord.created_at).label("day"),
                func.sum(UsageRecord.input_tokens),
                func.sum(UsageRecord.output_tokens),
            )
            .where(UsageRecord.tenant_id == tenant_id, UsageRecord.created_at >= since)
            .group_by("day")
            .order_by("day")
        )
    ).all()
    top_docs = (
        await db.execute(
            select(
                UsageRecord.document_id,
                Document.filename,
                func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens).label("tokens"),
            )
            .join(Document, Document.id == UsageRecord.document_id)
            .where(UsageRecord.tenant_id == tenant_id, UsageRecord.document_id.is_not(None))
            .group_by(UsageRecord.document_id, Document.filename)
            .order_by(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens).desc())
            .limit(10)
        )
    ).all()
    return {
        **_breakdown(rows),
        "days": days,
        "daily": [
            {"day": d.date().isoformat(), "input_tokens": int(i or 0), "output_tokens": int(o or 0)}
            for d, i, o in daily
        ],
        "top_documents": [
            {"document_id": str(i), "filename": f, "tokens": int(t or 0)} for i, f, t in top_docs
        ],
    }
