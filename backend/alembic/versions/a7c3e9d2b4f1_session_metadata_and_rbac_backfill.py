"""session metadata on refresh tokens + RBAC backfill

* refresh_tokens.user_agent / ip_address (shown in "active sessions")
* seed the permission catalog
* grant every permission to existing system "Admin" roles (they previously had
  none and relied on an insecure role-*name* bypass that has been removed)
* create the read-only system "Member" role for tenants that lack one

Non-destructive: only adds columns and rows.

Revision ID: a7c3e9d2b4f1
Revises: 75ffdcdd6f3e
Create Date: 2026-12-16 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7c3e9d2b4f1"
down_revision: str | Sequence[str] | None = "75ffdcdd6f3e"
branch_labels = None
depends_on = None

CATALOG = [
    ("users:read", "View users in tenant"),
    ("users:create", "Create users in tenant"),
    ("users:update", "Update users in tenant"),
    ("users:delete", "Delete users in tenant"),
    ("roles:read", "View roles"),
    ("roles:create", "Create custom roles"),
    ("roles:update", "Update roles and permissions"),
    ("roles:delete", "Delete custom roles"),
    ("memberships:read", "View tenant members"),
    ("memberships:invite", "Invite new members"),
    ("memberships:update", "Update member roles or status"),
    ("memberships:remove", "Remove members from tenant"),
    ("settings:read", "View tenant settings"),
    ("settings:update", "Update tenant settings"),
    ("audit_logs:read", "View tenant audit logs"),
    ("api_keys:create", "Create API keys"),
    ("api_keys:revoke", "Revoke API keys"),
]
MEMBER = ["users:read", "roles:read", "memberships:read", "settings:read"]


def upgrade() -> None:
    op.add_column("refresh_tokens", sa.Column("user_agent", sa.String(length=255), nullable=True))
    op.add_column("refresh_tokens", sa.Column("ip_address", sa.String(length=64), nullable=True))
    op.create_index("ix_refresh_tokens_user_active", "refresh_tokens", ["user_id", "revoked_at"])

    conn = op.get_bind()
    for code, desc in CATALOG:
        conn.execute(
            sa.text(
                "INSERT INTO permissions (id, code, description, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :code, :desc, now(), now()) ON CONFLICT (code) DO NOTHING"
            ),
            {"code": code, "desc": desc},
        )

    # Admin system roles get the full catalog.
    conn.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission_id, created_at) "
            "SELECT r.id, p.id, now() FROM roles r CROSS JOIN permissions p "
            "WHERE r.is_system AND r.name = 'Admin' "
            "ON CONFLICT DO NOTHING"
        )
    )

    # Read-only Member role for existing tenants.
    conn.execute(
        sa.text(
            "INSERT INTO roles (id, tenant_id, name, description, is_system, created_at, updated_at) "
            "SELECT gen_random_uuid(), t.id, 'Member', 'Read-only member', true, now(), now() FROM tenants t "
            "WHERE NOT EXISTS (SELECT 1 FROM roles r WHERE r.tenant_id = t.id AND lower(r.name) = 'member')"
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission_id, created_at) "
            "SELECT r.id, p.id, now() FROM roles r JOIN permissions p ON p.code = ANY(:codes) "
            "WHERE r.is_system AND r.name = 'Member' ON CONFLICT DO NOTHING"
        ),
        {"codes": MEMBER},
    )


def downgrade() -> None:
    op.drop_index("ix_refresh_tokens_user_active", table_name="refresh_tokens")
    op.drop_column("refresh_tokens", "ip_address")
    op.drop_column("refresh_tokens", "user_agent")
    # Seeded permissions/roles are intentionally kept (data, not schema).
