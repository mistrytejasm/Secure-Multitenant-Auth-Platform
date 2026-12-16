"""PostgreSQL Row-Level Security verified with direct SQL as the application role."""

import pytest
from sqlalchemy import text

from app.core.config import settings
from tests.helpers import API, signup

TENANT_TABLES = ["roles", "tenant_memberships", "api_keys", "invitations", "audit_logs"]


async def test_rls_enabled_and_forced(db_exec):
    rows = await db_exec(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(:t)",
        t=TENANT_TABLES,
    )
    assert len(rows) == len(TENANT_TABLES)
    assert all(r[1] and r[2] for r in rows), rows


async def test_app_role_cannot_bypass_rls(db_exec):
    role = await db_exec(
        "SELECT rolsuper, rolbypassrls, rolcanlogin FROM pg_roles WHERE rolname=:r", r=settings.DB_APP_ROLE
    )
    assert role and role[0] == (False, False, False)


@pytest.fixture
async def two_tenants(client):
    a = await signup(client, "rls-a")
    b = await signup(client, "rls-b")
    me_a = (await client.get(f"{API}/users/me", headers=a.h)).json()
    me_b = (await client.get(f"{API}/users/me", headers=b.h)).json()
    return me_a["tenant"]["id"], me_b["tenant"]["id"]


async def _as_app(admin_engine, tenant_id: str | None, sql: str, bypass: bool = False, **params):
    async with admin_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text(f'SET LOCAL ROLE "{settings.DB_APP_ROLE}"'))
            await conn.execute(
                text(
                    "SELECT set_config('app.current_tenant_id', :t, true), set_config('app.rls_bypass', :b, true)"
                ),
                {"t": tenant_id or "", "b": "on" if bypass else "off"},
            )
            result = await conn.execute(text(sql), params)
            return result.fetchall() if result.returns_rows else result.rowcount


async def test_direct_sql_sees_only_current_tenant(admin_engine, two_tenants):
    tid_a, tid_b = two_tenants
    rows = await _as_app(admin_engine, tid_a, "SELECT DISTINCT tenant_id::text FROM roles")
    assert {r[0] for r in rows} == {tid_a}
    rows = await _as_app(admin_engine, tid_a, "SELECT count(*) FROM roles WHERE tenant_id = :b", b=tid_b)
    assert rows[0][0] == 0  # explicit WHERE on another tenant still returns nothing


async def test_no_context_fails_closed(admin_engine, two_tenants):
    for table in TENANT_TABLES:
        rows = await _as_app(admin_engine, None, f"SELECT count(*) FROM {table}")  # noqa: S608
        assert rows[0][0] == 0, table


async def test_cross_tenant_write_blocked(admin_engine, two_tenants):
    tid_a, tid_b = two_tenants
    updated = await _as_app(
        admin_engine, tid_a, "UPDATE roles SET description='pwned' WHERE tenant_id = :b", b=tid_b
    )
    assert updated == 0
    with pytest.raises(Exception, match="row-level security"):
        await _as_app(
            admin_engine,
            tid_a,
            "INSERT INTO roles (id, tenant_id, name, is_system, created_at, updated_at) "
            "VALUES (gen_random_uuid(), :b, 'Injected', false, now(), now())",
            b=tid_b,
        )


async def test_context_does_not_leak_across_transactions(admin_engine, two_tenants):
    tid_a, _ = two_tenants
    async with admin_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text(f'SET LOCAL ROLE "{settings.DB_APP_ROLE}"'))
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": tid_a})
            assert (await conn.execute(text("SELECT count(*) FROM roles"))).scalar() > 0
        async with conn.begin():  # same pooled connection, new transaction
            await conn.execute(text(f'SET LOCAL ROLE "{settings.DB_APP_ROLE}"'))
            assert (await conn.execute(text("SELECT count(*) FROM roles"))).scalar() == 0


async def test_application_connections_run_as_app_role():
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        assert (await db.execute(text("SELECT current_user"))).scalar() == settings.DB_APP_ROLE
