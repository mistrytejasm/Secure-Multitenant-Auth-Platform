"""PostgreSQL Row-Level Security for tenant-owned tables

Creates a NOLOGIN, NOBYPASSRLS application role (``DB_APP_ROLE``, default
``saas_app``) that the API switches to with ``SET ROLE`` on every connection,
then enables + FORCEs RLS with a tenant-isolation policy on every table that
carries a ``tenant_id``.

Context variables (set transaction-locally by app.db.session):
  app.current_tenant_id  - the caller's tenant
  app.rls_bypass         - 'on' only for explicit cross-tenant auth flows

Revision ID: b8d4f0e3c5a2
Revises: a7c3e9d2b4f1
Create Date: 2026-12-16 23:05:00
"""

from collections.abc import Sequence

from alembic import op
from app.core.config import settings

revision: str = "b8d4f0e3c5a2"
down_revision: str | Sequence[str] | None = "a7c3e9d2b4f1"
branch_labels = None
depends_on = None

TENANT_TABLES = ["roles", "tenant_memberships", "api_keys", "invitations", "audit_logs"]

BYPASS = "current_setting('app.rls_bypass', true) = 'on'"
SAME_TENANT = "tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"


def _role() -> str:
    role = settings.DB_APP_ROLE.strip() or "saas_app"
    if not role.replace("_", "").isalnum():
        raise ValueError("DB_APP_ROLE must be a simple identifier")
    return role


def upgrade() -> None:
    role = _role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
            END IF;
        END $$;
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}")
    op.execute(f"REVOKE ALL ON alembic_version FROM {role}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}")
    # Allow the migration/login user to SET ROLE to the app role (no-op for superusers).
    op.execute(
        f"""
        DO $$
        BEGIN
            IF current_user <> '{role}' AND NOT pg_has_role(current_user, '{role}', 'MEMBER') THEN
                EXECUTE 'GRANT {role} TO ' || quote_ident(current_user);
            END IF;
        END $$;
        """
    )

    for table in TENANT_TABLES:
        # Rows without a tenant (user-level audit events) are only reachable in
        # explicit system context.
        check = f"{BYPASS} OR {SAME_TENANT}"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} USING ({BYPASS} OR {SAME_TENANT}) WITH CHECK ({check})"
        )


def downgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    # The role is left in place: other environments/connections may still use it.
