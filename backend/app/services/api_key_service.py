"""Tenant API keys: ``ak_live_<8 hex>.<secret>``. Only a SHA-256 of the secret is stored."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.security import constant_time_equals, hash_token
from app.db.session import set_system_context, set_tenant_context
from app.models.membership import TenantMembership
from app.models.role import Role
from app.models.security_models import ApiKey
from app.models.tenant import Tenant
from app.models.user import User
from app.services.rbac_service import get_role_permissions, validate_grant

KEY_PREFIX = "ak_live_"


@dataclass
class ApiKeyPrincipal:
    key: ApiKey
    tenant: Tenant
    creator: User
    permissions: frozenset[str]


def _serialize(k: ApiKey) -> dict:
    return {
        "id": k.id,
        "name": k.name,
        "key_prefix": k.key_prefix,
        "scopes": k.scopes,
        "is_active": k.is_active,
        "expires_at": k.expires_at,
        "last_used_at": k.last_used_at,
        "created_at": k.created_at,
    }


async def list_keys(db: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
    rows = await db.execute(
        select(ApiKey).where(ApiKey.tenant_id == tenant_id).order_by(ApiKey.created_at.desc())
    )
    return [_serialize(k) for k in rows.scalars().all()]


async def create_key(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    creator_id: uuid.UUID,
    name: str,
    scopes: list[str],
    expires_in_days: int | None,
    actor_permissions: frozenset[str],
) -> tuple[ApiKey, str]:
    validate_grant(set(scopes), actor_permissions)  # a key can never exceed its creator
    prefix = f"{KEY_PREFIX}{secrets.token_hex(4)}"
    secret = secrets.token_urlsafe(32)
    key = ApiKey(
        tenant_id=tenant_id,
        created_by_user_id=creator_id,
        name=name.strip(),
        key_prefix=prefix,
        secret_hash=hash_token(secret),
        scopes=sorted(set(scopes)),
        is_active=True,
        expires_at=(datetime.now(UTC) + timedelta(days=expires_in_days)) if expires_in_days else None,
    )
    db.add(key)
    await db.flush()
    return key, f"{prefix}.{secret}"


async def revoke_key(db: AsyncSession, tenant_id: uuid.UUID, key_id: uuid.UUID) -> ApiKey:
    key = (
        await db.execute(select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if key is None:
        raise NotFoundError("API key not found.")
    key.is_active = False
    await db.flush()
    return key


async def authenticate(db: AsyncSession, raw_key: str) -> ApiKeyPrincipal | None:
    prefix, _, secret = raw_key.strip().partition(".")
    if not prefix.startswith(KEY_PREFIX) or not secret or len(prefix) > 32:
        return None
    await set_system_context(db)  # tenant unknown until the key is found
    key = (await db.execute(select(ApiKey).where(ApiKey.key_prefix == prefix))).scalar_one_or_none()
    now = datetime.now(UTC)
    if (
        key is None
        or not constant_time_equals(key.secret_hash, hash_token(secret))
        or not key.is_active
        or (key.expires_at is not None and key.expires_at <= now)
    ):
        return None
    await set_tenant_context(db, key.tenant_id)  # drop bypass for the rest of the request

    row = (
        await db.execute(
            select(Tenant, User, Role)
            .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
            .join(User, User.id == TenantMembership.user_id)
            .join(Role, Role.id == TenantMembership.role_id)
            .where(
                Tenant.id == key.tenant_id,
                User.id == key.created_by_user_id,
                Tenant.is_active.is_(True),
                User.is_active.is_(True),
                TenantMembership.status == "active",
            )
        )
    ).one_or_none()
    if row is None:  # creator removed/suspended -> key stops working
        return None
    tenant, creator, role = row
    effective = frozenset(key.scopes) & await get_role_permissions(db, role.id)
    key.last_used_at = now
    await db.commit()
    return ApiKeyPrincipal(key=key, tenant=tenant, creator=creator, permissions=effective)
