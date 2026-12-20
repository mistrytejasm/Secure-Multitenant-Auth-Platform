"""Permission catalog, role management and privilege-escalation guards."""

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DomainError, NotFoundError, PermissionDeniedError
from app.models.membership import RolePermission, TenantMembership
from app.models.permission import Permission
from app.models.role import Role

SYSTEM_ADMIN_ROLE = "Admin"
SYSTEM_MEMBER_ROLE = "Member"

PERMISSION_CATALOG: list[tuple[str, str]] = [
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
    # RAG platform
    ("knowledge_bases:read", "View and search knowledge bases"),
    ("knowledge_bases:create", "Create knowledge bases"),
    ("knowledge_bases:manage", "Manage any knowledge base (settings, members, delete)"),
    ("documents:read", "View documents and processing status"),
    ("documents:upload", "Upload documents"),
    ("documents:delete", "Delete documents"),
    ("chat:use", "Ask questions over knowledge bases"),
    ("usage:read", "View tenant usage, tokens and quotas"),
]
ALL_PERMISSION_CODES = frozenset(code for code, _ in PERMISSION_CATALOG)
MEMBER_PERMISSIONS = frozenset(
    {
        "users:read",
        "roles:read",
        "memberships:read",
        "settings:read",
        "knowledge_bases:read",
        "documents:read",
        "chat:use",
    }
)


async def ensure_permissions_seeded(db: AsyncSession) -> dict[str, Permission]:
    existing = {p.code: p for p in (await db.execute(select(Permission))).scalars().all()}
    for code, desc in PERMISSION_CATALOG:
        if code not in existing:
            p = Permission(code=code, description=desc)
            db.add(p)
            existing[code] = p
    await db.flush()
    return existing


async def get_role_permissions(db: AsyncSession, role_id: uuid.UUID) -> frozenset[str]:
    rows = await db.execute(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role_id)
    )
    return frozenset(rows.scalars().all())


async def set_role_permissions(db: AsyncSession, role: Role, codes: set[str] | frozenset[str]) -> None:
    catalog = await ensure_permissions_seeded(db)
    await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for code in sorted(codes):
        db.add(RolePermission(role_id=role.id, permission_id=catalog[code].id))
    await db.flush()


async def create_default_roles(db: AsyncSession, tenant_id: uuid.UUID) -> Role:
    """Create the system roles for a new tenant and return the Admin role."""
    admin = Role(
        tenant_id=tenant_id, name=SYSTEM_ADMIN_ROLE, description="Tenant administrator", is_system=True
    )
    member = Role(
        tenant_id=tenant_id, name=SYSTEM_MEMBER_ROLE, description="Read-only member", is_system=True
    )
    db.add_all([admin, member])
    await db.flush()
    await set_role_permissions(db, admin, ALL_PERMISSION_CODES)
    await set_role_permissions(db, member, MEMBER_PERMISSIONS)
    return admin


def validate_grant(requested: set[str], actor_permissions: frozenset[str]) -> set[str]:
    """Reject unknown codes and any permission the actor does not hold (no escalation)."""
    unknown = requested - ALL_PERMISSION_CODES
    if unknown:
        raise DomainError(f"Unknown permissions: {', '.join(sorted(unknown))}")
    escalation = requested - actor_permissions
    if escalation:
        raise PermissionDeniedError(
            f"You cannot grant permissions you do not hold: {', '.join(sorted(escalation))}"
        )
    return requested


async def get_tenant_role(db: AsyncSession, tenant_id: uuid.UUID, role_id: uuid.UUID) -> Role:
    role = (
        await db.execute(select(Role).where(Role.id == role_id, Role.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if role is None:
        raise NotFoundError("Role not found.")
    return role


async def list_roles(db: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
    roles = (await db.execute(select(Role).where(Role.tenant_id == tenant_id).order_by(Role.name))).scalars()
    counts = dict(
        (
            await db.execute(
                select(TenantMembership.role_id, func.count())
                .where(TenantMembership.tenant_id == tenant_id)
                .group_by(TenantMembership.role_id)
            )
        ).all()
    )
    return [
        {
            "id": r.id,
            "name": r.name,
            "description": r.description,
            "is_system": r.is_system,
            "permissions": sorted(await get_role_permissions(db, r.id)),
            "member_count": counts.get(r.id, 0),
        }
        for r in roles
    ]


async def create_role(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    name: str,
    description: str | None,
    codes: set[str],
    actor_permissions: frozenset[str],
) -> Role:
    validate_grant(codes, actor_permissions)
    name = name.strip()
    if (
        await db.execute(
            select(Role.id).where(Role.tenant_id == tenant_id, func.lower(Role.name) == name.lower())
        )
    ).first():
        raise ConflictError("A role with this name already exists.")
    role = Role(tenant_id=tenant_id, name=name, description=description, is_system=False)
    db.add(role)
    await db.flush()
    await set_role_permissions(db, role, codes)
    return role


async def update_role(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    role_id: uuid.UUID,
    name: str | None,
    description: str | None,
    codes: set[str] | None,
    actor_permissions: frozenset[str],
    actor_role_id: uuid.UUID | None,
) -> Role:
    role = await get_tenant_role(db, tenant_id, role_id)
    if role.is_system and (name is not None or codes is not None):
        raise DomainError("System roles cannot be renamed or have their permissions changed.")
    if codes is not None:
        if actor_role_id == role.id:
            raise PermissionDeniedError("You cannot change the permissions of your own role.")
        validate_grant(codes, actor_permissions)
        # Removing permissions the actor doesn't hold is also an escalation vector
        # (it lets a lower role edit a higher one), so require them too.
        validate_grant(set(await get_role_permissions(db, role.id)), actor_permissions)
        await set_role_permissions(db, role, codes)
    if name is not None:
        role.name = name.strip()
    if description is not None:
        role.description = description
    await db.flush()
    return role


async def delete_role(db: AsyncSession, tenant_id: uuid.UUID, role_id: uuid.UUID) -> None:
    role = await get_tenant_role(db, tenant_id, role_id)
    if role.is_system:
        raise DomainError("System roles cannot be deleted.")
    in_use = (await db.execute(select(func.count()).where(TenantMembership.role_id == role.id))).scalar_one()
    if in_use:
        raise ConflictError("Role is assigned to members. Reassign them before deleting it.")
    await db.delete(role)
    await db.flush()
