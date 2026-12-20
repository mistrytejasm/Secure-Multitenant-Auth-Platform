"""Async engine, session factory and PostgreSQL Row-Level Security context.

RLS model
---------
Tenant-owned tables (roles, tenant_memberships, api_keys, invitations,
audit_logs) have FORCE ROW LEVEL SECURITY policies that only expose rows where

    tenant_id = current_setting('app.current_tenant_id')
    OR current_setting('app.rls_bypass') = 'on'

Both settings are applied with ``set_config(..., is_local => true)`` at the
start of *every* transaction (``after_begin`` hook), so they never leak to the
next request that reuses the pooled connection.

* Every session starts **fail-closed**: no tenant, no bypass -> no tenant rows.
* Tenant-scoped requests call :func:`set_tenant_context`.
* Authentication flows that legitimately work across tenants (login, register,
  refresh, accepting an invitation, listing "my tenants") call
  :func:`set_system_context` explicitly.

The connection runs ``SET ROLE <DB_APP_ROLE>`` on connect so policies apply
even if DATABASE_URL uses a superuser (local Docker). In production, connect
directly as a non-superuser, NOBYPASSRLS role.
"""

import uuid
from collections.abc import AsyncGenerator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import settings

_APP_ROLE = settings.DB_APP_ROLE.strip()
if _APP_ROLE and not _APP_ROLE.replace("_", "").isalnum():  # defensive: identifier is interpolated
    raise ValueError("DB_APP_ROLE must be a simple identifier")


def _set_app_role(dbapi_connection, _record) -> None:  # pragma: no cover - exercised at runtime
    """Switch every new physical connection to the non-superuser app role."""
    if not _APP_ROLE:
        return

    async def _apply(conn):
        exists = await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", _APP_ROLE)
        if exists:
            await conn.execute(f'SET ROLE "{_APP_ROLE}"')

    dbapi_connection.run_async(_apply)


def make_engine(pooled: bool = True) -> AsyncEngine:
    """Create an async engine with the RLS role hook attached.

    Args:
        pooled: ``True`` for the long-lived API process (QueuePool sized from
            settings). ``False`` for Celery workers, which run each task in a
            fresh event loop via ``asyncio.run`` - asyncpg connections are bound
            to the loop that created them, so pooling across tasks would break.

    Pool sizing: ``DB_POOL_SIZE`` steady connections + ``DB_MAX_OVERFLOW``
    burst; a request waits at most ``DB_POOL_TIMEOUT_SECONDS`` for a
    connection, then fails fast instead of hanging (pool exhaustion).
    """
    if pooled:
        new_engine = create_async_engine(
            settings.DATABASE_URL,
            echo=settings.DEBUG,
            pool_pre_ping=True,
            pool_size=settings.DB_POOL_SIZE,
            max_overflow=settings.DB_MAX_OVERFLOW,
            pool_timeout=settings.DB_POOL_TIMEOUT_SECONDS,
        )
    else:
        new_engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    event.listen(new_engine.sync_engine, "connect", _set_app_role)
    return new_engine


engine = make_engine(pooled=True)


class RLSSession(Session):
    """Sync session class backing AsyncSession; carries RLS context in ``info``."""


@event.listens_for(RLSSession, "after_begin")
def _apply_rls_context(session: Session, _transaction, connection) -> None:
    tenant_id = session.info.get("tenant_id")
    bypass = session.info.get("rls_bypass", False)
    connection.execute(
        text(
            "SELECT set_config('app.current_tenant_id', :tid, true),"
            " set_config('app.rls_bypass', :bypass, true)"
        ),
        {"tid": str(tenant_id) if tenant_id else "", "bypass": "on" if bypass else "off"},
    )


def make_session_factory(bind: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Session factory whose sessions carry RLS context (see module docstring)."""
    return async_sessionmaker(
        bind=bind,
        class_=AsyncSession,
        sync_session_class=RLSSession,
        expire_on_commit=False,
        autoflush=False,
    )


AsyncSessionLocal = make_session_factory(engine)


async def _apply_now(db: AsyncSession) -> None:
    if db.in_transaction():
        await db.execute(
            text(
                "SELECT set_config('app.current_tenant_id', :tid, true),"
                " set_config('app.rls_bypass', :bypass, true)"
            ),
            {
                "tid": str(db.info.get("tenant_id") or ""),
                "bypass": "on" if db.info.get("rls_bypass") else "off",
            },
        )


async def set_tenant_context(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Restrict the session to one tenant (and drop any system bypass)."""
    db.info["tenant_id"] = tenant_id
    db.info["rls_bypass"] = False
    await _apply_now(db)


async def set_system_context(db: AsyncSession) -> None:
    """Allow cross-tenant access for trusted authentication flows only."""
    db.info["rls_bypass"] = True
    await _apply_now(db)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: one session per request, always closed afterwards.

    The ``async with`` guarantees the connection returns to the pool even when
    the endpoint raises, which is what prevents pool leaks.
    """
    async with AsyncSessionLocal() as session:
        yield session
