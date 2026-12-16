"""Tenant membership and invitation management."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ConflictError, DomainError, NotFoundError, PermissionDeniedError
from app.core.security import generate_token, hash_token
from app.db.session import set_system_context, set_tenant_context
from app.models.membership import TenantMembership
from app.models.role import Role
from app.models.security_models import Invitation
from app.models.tenant import Tenant
from app.models.user import User
from app.services.rbac_service import SYSTEM_ADMIN_ROLE, get_role_permissions, get_tenant_role, validate_grant


async def list_members(db: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
    rows = await db.execute(
        select(TenantMembership, User, Role)
        .join(User, User.id == TenantMembership.user_id)
        .join(Role, Role.id == TenantMembership.role_id)
        .where(TenantMembership.tenant_id == tenant_id)
        .order_by(User.name)
    )
    return [
        {
            "id": m.id,
            "user_id": u.id,
            "name": u.name,
            "email": u.email,
            "role_id": r.id,
            "role_name": r.name,
            "status": m.status,
            "joined_at": m.created_at,
        }
        for m, u, r in rows.all()
    ]


async def _get_membership(
    db: AsyncSession, tenant_id: uuid.UUID, membership_id: uuid.UUID
) -> TenantMembership:
    m = (
        await db.execute(
            select(TenantMembership).where(
                TenantMembership.id == membership_id, TenantMembership.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if m is None:
        raise NotFoundError("Membership not found.")
    return m


async def _is_active_admin(db: AsyncSession, m: TenantMembership) -> bool:
    role = await db.get(Role, m.role_id)
    return m.status == "active" and role is not None and role.is_system and role.name == SYSTEM_ADMIN_ROLE


async def _ensure_other_admin_exists(db: AsyncSession, tenant_id: uuid.UUID, excluding: uuid.UUID) -> None:
    count = (
        await db.execute(
            select(func.count())
            .select_from(TenantMembership)
            .join(Role, Role.id == TenantMembership.role_id)
            .where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.status == "active",
                TenantMembership.id != excluding,
                Role.is_system.is_(True),
                Role.name == SYSTEM_ADMIN_ROLE,
            )
        )
    ).scalar_one()
    if count == 0:
        raise ConflictError("The organization must keep at least one active Admin.")


async def _guard_target(
    db: AsyncSession, target: TenantMembership, actor_membership_id: uuid.UUID | None, actor_permissions
) -> None:
    if actor_membership_id is not None and target.id == actor_membership_id:
        raise PermissionDeniedError("You cannot change or remove your own membership.")
    # A member may only manage someone whose role is within their own permissions.
    validate_grant(set(await get_role_permissions(db, target.role_id)), actor_permissions)


async def update_membership(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    role_id: uuid.UUID | None,
    status: str | None,
    actor_membership_id: uuid.UUID | None,
    actor_permissions: frozenset[str],
) -> TenantMembership:
    m = await _get_membership(db, tenant_id, membership_id)
    await _guard_target(db, m, actor_membership_id, actor_permissions)
    was_admin = await _is_active_admin(db, m)

    if role_id is not None:
        role = await get_tenant_role(db, tenant_id, role_id)  # 404 for other tenants' roles
        validate_grant(set(await get_role_permissions(db, role.id)), actor_permissions)
        m.role_id = role.id
    if status is not None:
        m.status = status
    await db.flush()
    if was_admin and not await _is_active_admin(db, m):
        await _ensure_other_admin_exists(db, tenant_id, m.id)
    return m


async def remove_membership(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    actor_membership_id: uuid.UUID | None,
    actor_permissions: frozenset[str],
) -> TenantMembership:
    m = await _get_membership(db, tenant_id, membership_id)
    await _guard_target(db, m, actor_membership_id, actor_permissions)
    if await _is_active_admin(db, m):
        await _ensure_other_admin_exists(db, tenant_id, m.id)
    await db.delete(m)
    await db.flush()
    return m


# ------------------------------------------------------------------ invitations
async def invite(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    email: str,
    role_id: uuid.UUID,
    inviter_id: uuid.UUID,
    actor_permissions: frozenset[str],
) -> tuple[Invitation, str]:
    email = email.strip().lower()
    role = await get_tenant_role(db, tenant_id, role_id)
    validate_grant(set(await get_role_permissions(db, role.id)), actor_permissions)

    already_member = (
        await db.execute(
            select(TenantMembership.id)
            .join(User, User.id == TenantMembership.user_id)
            .where(TenantMembership.tenant_id == tenant_id, User.email == email)
        )
    ).first()
    if already_member:
        raise ConflictError("This person is already a member of the organization.")

    now = datetime.now(UTC)
    pending = (
        await db.execute(
            select(Invitation).where(
                Invitation.tenant_id == tenant_id, Invitation.email == email, Invitation.status == "pending"
            )
        )
    ).scalars()
    for old in pending:
        old.status = "revoked"

    raw = generate_token()
    inv = Invitation(
        tenant_id=tenant_id,
        email=email,
        role_id=role.id,
        invited_by_user_id=inviter_id,
        token_hash=hash_token(raw),
        status="pending",
        expires_at=now + timedelta(days=settings.INVITATION_EXPIRE_DAYS),
    )
    db.add(inv)
    await db.flush()
    return inv, raw


async def list_invitations(db: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
    rows = await db.execute(
        select(Invitation, Role.name)
        .join(Role, Role.id == Invitation.role_id)
        .where(Invitation.tenant_id == tenant_id, Invitation.status == "pending")
        .order_by(Invitation.created_at.desc())
    )
    now = datetime.now(UTC)
    return [
        {
            "id": i.id,
            "email": i.email,
            "role_id": i.role_id,
            "role_name": role_name,
            "expires_at": i.expires_at,
            "expired": i.expires_at <= now,
            "created_at": i.created_at,
        }
        for i, role_name in rows.all()
    ]


async def revoke_invitation(db: AsyncSession, tenant_id: uuid.UUID, invitation_id: uuid.UUID) -> None:
    inv = (
        await db.execute(
            select(Invitation).where(Invitation.id == invitation_id, Invitation.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if inv is None or inv.status != "pending":
        raise NotFoundError("Invitation not found.")
    inv.status = "revoked"
    await db.flush()


async def accept_invitation(db: AsyncSession, user: User, raw_token: str) -> tuple[Invitation, Tenant]:
    await set_system_context(db)  # the invitation's tenant is unknown until looked up
    inv = (
        await db.execute(
            select(Invitation).where(Invitation.token_hash == hash_token(raw_token)).with_for_update()
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if inv is None or inv.status != "pending" or inv.expires_at <= now:
        raise DomainError("Invalid or expired invitation.")
    if inv.email != user.email.lower():
        raise PermissionDeniedError("This invitation was sent to a different email address.")
    await set_tenant_context(db, inv.tenant_id)
    tenant = await db.get(Tenant, inv.tenant_id)
    if tenant is None or not tenant.is_active:
        raise DomainError("Invalid or expired invitation.")

    existing = (
        await db.execute(
            select(TenantMembership).where(
                TenantMembership.tenant_id == inv.tenant_id, TenantMembership.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            TenantMembership(tenant_id=inv.tenant_id, user_id=user.id, role_id=inv.role_id, status="active")
        )
    inv.status = "accepted"
    inv.accepted_at = now
    await db.flush()
    return inv, tenant
