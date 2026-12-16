import logging
import uuid
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import client_ip
from app.models.security_models import AuditLog, LoginAttempt

logger = logging.getLogger("audit")


@dataclass(frozen=True)
class RequestMeta:
    ip_address: str | None = None
    user_agent: str | None = None

    @classmethod
    def from_request(cls, request: Request) -> "RequestMeta":
        ua = request.headers.get("user-agent")
        return cls(ip_address=client_ip(request), user_agent=ua[:255] if ua else None)


async def record_audit_event(
    db: AsyncSession,
    event_type: str,
    *,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    meta: RequestMeta | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    details: dict | None = None,
) -> None:
    """Persist a security event. ``details`` must never contain secrets or raw tokens."""
    db.add(
        AuditLog(
            event_type=event_type,
            user_id=user_id,
            tenant_id=tenant_id,
            ip_address=(meta.ip_address if meta else ip_address),
            user_agent=((meta.user_agent if meta else user_agent) or None),
            details=details or {},
        )
    )
    logger.info("audit event=%s user=%s tenant=%s", event_type, user_id, tenant_id)
    if not db.info.get("rls_bypass") and (tenant_id is None or db.info.get("tenant_id") != tenant_id):
        # Audit rows are trusted server-side records that may be written outside the
        # session's tenant context (user-level events, logout, MFA). Elevate for this
        # single flush only, then restore the caller's context.
        await db.execute(text("SELECT set_config('app.rls_bypass', 'on', true)"))
        try:
            await db.flush()
        finally:
            await db.execute(text("SELECT set_config('app.rls_bypass', 'off', true)"))
    else:
        await db.flush()


async def record_login_attempt(
    db: AsyncSession, email: str, meta: RequestMeta, succeeded: bool, failure_reason: str | None = None
) -> None:
    db.add(
        LoginAttempt(
            email=email[:255],
            ip_address=meta.ip_address,
            succeeded=succeeded,
            failure_reason=failure_reason,
        )
    )
    await db.flush()
