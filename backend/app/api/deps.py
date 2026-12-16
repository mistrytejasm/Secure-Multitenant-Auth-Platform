"""Authentication & authorization dependencies.

Every tenant-scoped endpoint depends on :func:`require_permission`, which:

1. authenticates the caller (Bearer access token **or** ``X-API-Key``),
2. re-reads the *current* user / tenant / membership / role from the database
   (JWT role claims are never trusted for authorization),
3. pins the DB session to the caller's tenant (PostgreSQL RLS context),
4. checks the permission and records denials in the audit log.
"""

import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limit import enforce_rate_limit
from app.core.security import decode_access_token
from app.core.token_store import is_access_token_revoked
from app.db.session import get_db, set_tenant_context
from app.models.membership import TenantMembership
from app.models.role import Role
from app.models.security_models import ApiKey
from app.models.tenant import Tenant
from app.models.user import User
from app.services import api_key_service
from app.services.audit_service import RequestMeta, record_audit_event
from app.services.rbac_service import get_role_permissions

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "Not authenticated.") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def get_redis(request: Request):
    return getattr(request.app.state, "redis", None)


async def get_token_payload(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if credentials is None:
        raise _unauthorized()
    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid or expired access token.") from None
    if await is_access_token_revoked(get_redis(request), payload):
        raise _unauthorized("Token has been revoked.")
    return payload


async def get_current_user(
    payload: dict = Depends(get_token_payload),
    db: AsyncSession = Depends(get_db),
) -> User:
    user = await db.get(User, uuid.UUID(payload["sub"]))
    if user is None or not user.is_active or not user.is_email_verified:
        raise _unauthorized("User account is inactive or unverified.")
    return user


@dataclass
class AuthContext:
    tenant: Tenant
    permissions: frozenset[str]
    user: User | None = None
    membership: TenantMembership | None = None
    role: Role | None = None
    api_key: ApiKey | None = None
    token_payload: dict | None = None

    @property
    def actor_id(self) -> uuid.UUID:
        if self.user is not None:
            return self.user.id
        if self.api_key is None:
            raise RuntimeError("AuthContext has neither a user nor an API key")
        return self.api_key.created_by_user_id

    def has(self, code: str) -> bool:
        return code in self.permissions


async def get_auth_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    if x_api_key and credentials is None:
        principal = await api_key_service.authenticate(db, x_api_key)
        if principal is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key.")
        await enforce_rate_limit(
            request, f"apikey:{principal.key.id}", settings.RATE_LIMIT_API_KEY_PER_MINUTE, 60
        )
        return AuthContext(tenant=principal.tenant, permissions=principal.permissions, api_key=principal.key)

    payload = await get_token_payload(request, credentials)
    user = await get_current_user(payload, db)
    tenant_id = uuid.UUID(payload["tid"])
    await set_tenant_context(db, tenant_id)

    row = (
        await db.execute(
            select(Tenant, TenantMembership, Role)
            .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
            .join(Role, Role.id == TenantMembership.role_id)
            .where(
                Tenant.id == tenant_id,
                TenantMembership.user_id == user.id,
                TenantMembership.status == "active",
                Tenant.is_active.is_(True),
            )
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Active organization membership required.")
    tenant, membership, role = row
    return AuthContext(
        tenant=tenant,
        permissions=await get_role_permissions(db, role.id),
        user=user,
        membership=membership,
        role=role,
        token_payload=payload,
    )


async def get_user_context(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    """Tenant context that must belong to an interactive user (not an API key)."""
    if ctx.user is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This endpoint requires a user session.")
    return ctx


def require_permission(*codes: str):
    """``Depends(require_permission("users:read"))`` - all listed codes are required."""

    async def checker(
        request: Request,
        ctx: AuthContext = Depends(get_auth_context),
        db: AsyncSession = Depends(get_db),
    ) -> AuthContext:
        missing = [c for c in codes if c not in ctx.permissions]
        if missing:
            await record_audit_event(
                db,
                "authz.denied",
                user_id=ctx.actor_id,
                tenant_id=ctx.tenant.id,
                meta=RequestMeta.from_request(request),
                details={"missing": missing, "path": request.url.path, "method": request.method},
            )
            await db.commit()
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, f"Missing required permission: {', '.join(missing)}"
            )
        return ctx

    return checker


def require_role(*role_names: str):
    async def checker(ctx: AuthContext = Depends(get_user_context)) -> AuthContext:
        if ctx.role is None or ctx.role.name not in role_names:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role.")
        return ctx

    return checker
