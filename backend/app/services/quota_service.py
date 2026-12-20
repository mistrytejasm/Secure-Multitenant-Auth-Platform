"""Tenant quotas (storage bytes, monthly LLM/embedding tokens).

Why PostgreSQL and not Redis: quotas are durable business data (they decide
what a tenant can use this month). Losing them on a Redis restart would reset
usage. A single conditional UPDATE is atomic in PostgreSQL::

    UPDATE tenant_usage_counters
       SET used = used + :amount
     WHERE tenant_id = :t AND metric = :m AND period = :p
       AND used + :amount <= limit_value
    RETURNING used

Two concurrent requests both reserving the last 100 tokens serialize on the
row lock: the first succeeds, the second's ``WHERE`` no longer matches and it
gets zero rows -> :class:`QuotaExceededError`. No read-then-write race exists.

Reservation pattern for tokens (we don't know the exact count before calling
the LLM)::

    reserve(estimate)  ->  call model  ->  settle(actual - estimate)

``settle`` may make ``used`` slightly exceed the limit when the estimate was
low; that's accepted (bounded by one request) and the next reservation fails.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import QuotaExceededError
from app.core.metrics import quota_rejections

STORAGE = "storage_bytes"
TOKENS = "tokens"
LIFETIME = "lifetime"


def current_period() -> str:
    """Monthly period key, e.g. ``2026-12``."""
    return datetime.now(UTC).strftime("%Y-%m")


def _default_limit(metric: str) -> int:
    return (
        settings.DEFAULT_TENANT_STORAGE_QUOTA_BYTES
        if metric == STORAGE
        else settings.DEFAULT_TENANT_MONTHLY_TOKEN_QUOTA
    )


async def _ensure_row(db: AsyncSession, tenant_id: uuid.UUID, metric: str, period: str) -> None:
    await db.execute(
        text(
            "INSERT INTO tenant_usage_counters (tenant_id, metric, period, used, limit_value, updated_at) "
            "VALUES (:t, :m, :p, 0, :l, now()) ON CONFLICT DO NOTHING"
        ),
        {"t": tenant_id, "m": metric, "p": period, "l": _default_limit(metric)},
    )


async def reserve(
    db: AsyncSession, tenant_id: uuid.UUID, metric: str, amount: int, period: str | None = None
) -> int:
    """Atomically add ``amount`` to a counter if it stays within the limit.

    Does **not** commit: the reservation is part of the caller's transaction,
    so if the caller rolls back (e.g. document registration fails) the
    reservation disappears with it.

    Returns:
        New ``used`` value.
    Raises:
        QuotaExceededError: the limit would be exceeded.
    """
    period = period or (LIFETIME if metric == STORAGE else current_period())
    if amount <= 0:
        return 0
    await _ensure_row(db, tenant_id, metric, period)
    row = (
        await db.execute(
            text(
                "UPDATE tenant_usage_counters SET used = used + :a, updated_at = now() "
                "WHERE tenant_id = :t AND metric = :m AND period = :p AND used + :a <= limit_value "
                "RETURNING used"
            ),
            {"a": amount, "t": tenant_id, "m": metric, "p": period},
        )
    ).first()
    if row is None:
        quota_rejections.add(1, {"metric": metric})
        label = "storage" if metric == STORAGE else "monthly token"
        raise QuotaExceededError(f"Your organization's {label} quota would be exceeded.")
    return int(row[0])


async def adjust(
    db: AsyncSession, tenant_id: uuid.UUID, metric: str, delta: int, period: str | None = None
) -> None:
    """Unconditionally add ``delta`` (may be negative) - used to settle or release.

    Never drives ``used`` below zero. Does not commit.
    """
    if delta == 0:
        return
    period = period or (LIFETIME if metric == STORAGE else current_period())
    await _ensure_row(db, tenant_id, metric, period)
    await db.execute(
        text(
            "UPDATE tenant_usage_counters SET used = GREATEST(0, used + :d), updated_at = now() "
            "WHERE tenant_id = :t AND metric = :m AND period = :p"
        ),
        {"d": delta, "t": tenant_id, "m": metric, "p": period},
    )


async def get_status(db: AsyncSession, tenant_id: uuid.UUID) -> dict:
    """Current usage vs limits for the usage dashboard."""
    out = {}
    for metric, period in ((STORAGE, LIFETIME), (TOKENS, current_period())):
        await _ensure_row(db, tenant_id, metric, period)
        used, limit = (
            await db.execute(
                text(
                    "SELECT used, limit_value FROM tenant_usage_counters "
                    "WHERE tenant_id = :t AND metric = :m AND period = :p"
                ),
                {"t": tenant_id, "m": metric, "p": period},
            )
        ).one()
        out[metric] = {"used": int(used), "limit": int(limit), "period": period}
    return out


async def set_limit(
    db: AsyncSession, tenant_id: uuid.UUID, metric: str, limit: int, period: str | None = None
) -> None:
    """Set a tenant's limit (admin/ops tooling and tests). Does not commit."""
    period = period or (LIFETIME if metric == STORAGE else current_period())
    await _ensure_row(db, tenant_id, metric, period)
    await db.execute(
        text(
            "UPDATE tenant_usage_counters SET limit_value = :l WHERE tenant_id = :t AND metric = :m AND period = :p"
        ),
        {"l": limit, "t": tenant_id, "m": metric, "p": period},
    )
