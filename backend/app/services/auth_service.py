"""Authentication business logic: registration, verification, login (+MFA),
refresh-token rotation, logout, sessions and password management.

All functions take an ``AsyncSession`` and leave committing to the caller
unless stated otherwise. Errors are raised as ``DomainError`` subclasses.
"""

import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import jwt
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AuthenticationError, DomainError, PermissionDeniedError
from app.core.security import (
    create_access_token,
    create_mfa_challenge_token,
    decode_token,
    dummy_password_check,
    generate_refresh_token,
    generate_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.core.token_store import consume_once, revoke_all_for_user
from app.db.session import set_system_context
from app.models.membership import TenantMembership
from app.models.refresh_token import RefreshToken
from app.models.role import Role
from app.models.tenant import Tenant
from app.models.token import EmailVerificationToken, PasswordResetToken
from app.models.user import User
from app.services import mfa_service
from app.services.audit_service import RequestMeta, record_audit_event, record_login_attempt
from app.services.rbac_service import create_default_roles

GENERIC_LOGIN_ERROR = "Invalid email, password, or organization."


# --------------------------------------------------------------------------- results
@dataclass
class IssuedTokens:
    access_token: str
    refresh_token: str
    expires_in: int
    tenant_id: uuid.UUID
    user_id: uuid.UUID


@dataclass
class MfaChallenge:
    mfa_token: str


@dataclass
class TenantSelection:
    tenants: list[dict] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(UTC)


def create_tenant_slug(company_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", company_name.lower()).strip("-")[:80] or "org"
    return f"{slug}-{uuid.uuid4().hex[:8]}"


# --------------------------------------------------------------------------- sessions
async def issue_session(
    db: AsyncSession,
    user: User,
    tenant: Tenant,
    role: Role,
    meta: RequestMeta,
    family_id: uuid.UUID | None = None,
) -> IssuedTokens:
    raw = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            tenant_id=tenant.id,
            token_hash=hash_token(raw),
            family_id=family_id or uuid.uuid4(),
            expires_at=_now() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            user_agent=meta.user_agent,
            ip_address=meta.ip_address,
        )
    )
    await db.flush()
    return IssuedTokens(
        access_token=create_access_token(user.id, tenant.id, role.name),
        refresh_token=raw,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        tenant_id=tenant.id,
        user_id=user.id,
    )


async def _active_memberships(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Tenant, TenantMembership, Role]]:
    await set_system_context(db)  # cross-tenant lookup of the user's own memberships
    rows = await db.execute(
        select(Tenant, TenantMembership, Role)
        .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
        .join(Role, Role.id == TenantMembership.role_id)
        .where(
            TenantMembership.user_id == user_id,
            TenantMembership.status == "active",
            Tenant.is_active.is_(True),
        )
        .order_by(Tenant.name)
    )
    return [tuple(r) for r in rows.all()]


async def list_user_tenants(db: AsyncSession, user_id: uuid.UUID) -> list[dict]:
    return [
        {"tenant_id": t.id, "name": t.name, "slug": t.slug, "role": r.name}
        for t, _, r in await _active_memberships(db, user_id)
    ]


async def _revoke_user_refresh_tokens(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def _revoke_family(db: AsyncSession, family_id: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


# --------------------------------------------------------------------------- registration
async def register_user(
    db: AsyncSession, *, name: str, email: str, password: str, company_name: str, meta: RequestMeta
) -> tuple[User, str] | None:
    """Atomically create tenant, user, system roles, membership and a verification token.

    Returns None when the email is already registered. Callers must respond exactly as for a
    new registration (no account enumeration); the existing owner is notified by email instead.
    """
    normalized_email = email.strip().lower()
    await set_system_context(db)
    if (await db.execute(select(User.id).where(User.email == normalized_email))).first():
        hash_password(password)  # keep response timing identical to a real registration
        await record_audit_event(
            db, "auth.registration_duplicate", details={"email": normalized_email}, meta=meta
        )
        await db.commit()
        return None

    tenant = Tenant(name=company_name.strip(), slug=create_tenant_slug(company_name), is_active=True)
    user = User(
        name=name.strip(),
        email=normalized_email,
        password_hash=hash_password(password),
        is_email_verified=False,
        is_active=True,
        mfa_enabled=False,
    )
    db.add_all([tenant, user])
    await db.flush()
    admin_role = await create_default_roles(db, tenant.id)
    db.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role_id=admin_role.id, status="active"))

    raw_token = generate_token()
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=_now() + timedelta(minutes=settings.EMAIL_VERIFICATION_EXPIRE_MINUTES),
        )
    )
    await record_audit_event(db, "auth.registered", user_id=user.id, tenant_id=tenant.id, meta=meta)
    try:
        await db.commit()
    except IntegrityError:  # concurrent registration of the same email
        await db.rollback()
        return None
    return user, raw_token


async def verify_email(db: AsyncSession, raw_token: str) -> bool:
    record = (
        await db.execute(
            select(EmailVerificationToken)
            .where(EmailVerificationToken.token_hash == hash_token(raw_token))
            .with_for_update()  # concurrent consumption -> exactly one winner
        )
    ).scalar_one_or_none()
    now = _now()
    if record is None or record.used_at is not None or record.expires_at <= now:
        return False
    user = await db.get(User, record.user_id)
    if user is None:
        return False
    user.is_email_verified = True
    record.used_at = now
    await record_audit_event(db, "auth.email_verified", user_id=user.id)
    await db.commit()
    return True


async def create_verification_token(db: AsyncSession, email: str) -> tuple[str, str] | None:
    """For resend: returns (email, raw_token) only for existing unverified users."""
    user = (await db.execute(select(User).where(User.email == email.strip().lower()))).scalar_one_or_none()
    if user is None or user.is_email_verified or not user.is_active:
        return None
    now = _now()
    await db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)  # invalidate older links
    )
    raw = generate_token()
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_token(raw),
            expires_at=now + timedelta(minutes=settings.EMAIL_VERIFICATION_EXPIRE_MINUTES),
        )
    )
    await db.commit()
    return user.email, raw


# --------------------------------------------------------------------------- login
async def login(
    db: AsyncSession, *, email: str, password: str, tenant_slug: str | None, meta: RequestMeta
) -> IssuedTokens | MfaChallenge | TenantSelection:
    normalized_email = email.strip().lower()
    user = (await db.execute(select(User).where(User.email == normalized_email))).scalar_one_or_none()

    async def fail(reason: str, user_id=None, detail=GENERIC_LOGIN_ERROR, code=401):
        await record_login_attempt(db, normalized_email, meta, False, reason)
        if user_id:
            await record_audit_event(
                db, "auth.login_failed", user_id=user_id, meta=meta, details={"reason": reason}
            )
        await db.commit()
        raise DomainError(detail, status_code=code)

    if user is None:
        dummy_password_check(password)  # equalise timing
        await fail("unknown_email")
    if not verify_password(password, user.password_hash):
        await fail("bad_password", user.id)
    # From here the password is proven, so specific messages do not enable enumeration.
    if not user.is_active:
        await fail("user_inactive", user.id)
    if not user.is_email_verified:
        await fail("email_unverified", user.id, "Email address not verified.", 403)

    memberships = await _active_memberships(db, user.id)
    if tenant_slug:
        slug = tenant_slug.strip().lower()
        memberships = [m for m in memberships if m[0].slug == slug]
    if not memberships:
        await fail("no_active_membership", user.id)
    if len(memberships) > 1:
        await db.commit()
        return TenantSelection([{"slug": t.slug, "name": t.name, "role": r.name} for t, _, r in memberships])

    tenant, _, role = memberships[0]
    if user.mfa_enabled:
        await record_audit_event(
            db, "auth.mfa_challenge_issued", user_id=user.id, tenant_id=tenant.id, meta=meta
        )
        await db.commit()
        return MfaChallenge(create_mfa_challenge_token(user.id, tenant.id))

    tokens = await issue_session(db, user, tenant, role, meta)
    await record_login_attempt(db, normalized_email, meta, True)
    await record_audit_event(db, "auth.login_succeeded", user_id=user.id, tenant_id=tenant.id, meta=meta)
    await db.commit()
    return tokens


async def complete_mfa_login(
    db: AsyncSession,
    redis: Redis | None,
    *,
    mfa_token: str,
    code: str | None,
    recovery_code: str | None,
    meta: RequestMeta,
) -> IssuedTokens:
    try:
        payload = decode_token(mfa_token, "mfa_challenge")
    except jwt.InvalidTokenError:
        raise AuthenticationError("MFA challenge is invalid or expired.") from None

    user = await db.get(User, uuid.UUID(payload["sub"]))
    if user is None or not user.is_active or not user.mfa_enabled:
        raise AuthenticationError("MFA challenge is invalid or expired.")
    if not await mfa_service.verify_second_factor(db, redis, user, code, recovery_code):
        await record_audit_event(db, "auth.mfa_failed", user_id=user.id, meta=meta)
        await db.commit()
        raise AuthenticationError("Invalid authentication code.")
    # Challenge tokens are single-use.
    if not await consume_once(
        redis, f"mfa:challenge:{payload['jti']}", settings.MFA_CHALLENGE_EXPIRE_SECONDS + 60
    ):
        raise AuthenticationError("MFA challenge has already been used.")

    tenant_id = uuid.UUID(payload["tid"])
    match = [m for m in await _active_memberships(db, user.id) if m[0].id == tenant_id]
    if not match:
        raise AuthenticationError(GENERIC_LOGIN_ERROR)
    tenant, _, role = match[0]
    tokens = await issue_session(db, user, tenant, role, meta)
    await record_login_attempt(db, user.email, meta, True)
    await record_audit_event(
        db,
        "auth.login_succeeded",
        user_id=user.id,
        tenant_id=tenant.id,
        meta=meta,
        details={"mfa": "recovery_code" if recovery_code else "totp"},
    )
    await db.commit()
    return tokens


async def switch_tenant(db: AsyncSession, user: User, tenant_slug: str, meta: RequestMeta) -> IssuedTokens:
    match = [m for m in await _active_memberships(db, user.id) if m[0].slug == tenant_slug.strip().lower()]
    if not match:
        raise PermissionDeniedError("You are not an active member of that organization.")
    tenant, _, role = match[0]
    tokens = await issue_session(db, user, tenant, role, meta)
    await record_audit_event(db, "auth.tenant_switched", user_id=user.id, tenant_id=tenant.id, meta=meta)
    await db.commit()
    return tokens


# --------------------------------------------------------------------------- refresh / logout
async def refresh_session(db: AsyncSession, raw_refresh_token: str, meta: RequestMeta) -> IssuedTokens:
    """Rotate a refresh token. Exactly one concurrent caller can win (row lock)."""
    await set_system_context(db)
    token = (
        await db.execute(
            select(RefreshToken)
            .where(RefreshToken.token_hash == hash_token(raw_refresh_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        raise AuthenticationError("Invalid refresh token.")

    now = _now()
    if token.revoked_at is not None:
        rotated_recently = token.replaced_by_id is not None and token.revoked_at > now - timedelta(
            seconds=settings.REFRESH_REUSE_GRACE_SECONDS
        )
        if not rotated_recently:
            # Confirmed reuse of a consumed token: assume theft, kill the whole family.
            await _revoke_family(db, token.family_id)
            await record_audit_event(
                db,
                "auth.refresh_token_reuse_detected",
                user_id=token.user_id,
                tenant_id=token.tenant_id,
                meta=meta,
                details={"family_id": str(token.family_id)},
            )
            await db.commit()
        raise AuthenticationError("Refresh token is invalid or expired.")

    if token.expires_at <= now:
        token.revoked_at = now
        await db.commit()
        raise AuthenticationError("Refresh token is invalid or expired.")

    row = (
        await db.execute(
            select(User, Tenant, Role)
            .join(TenantMembership, TenantMembership.user_id == User.id)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .join(Role, Role.id == TenantMembership.role_id)
            .where(
                User.id == token.user_id,
                Tenant.id == token.tenant_id,
                TenantMembership.status == "active",
            )
        )
    ).one_or_none()
    if row is None or not row[0].is_active or not row[0].is_email_verified or not row[1].is_active:
        await _revoke_family(db, token.family_id)
        await db.commit()
        raise AuthenticationError("Refresh token is invalid or expired.")

    user, tenant, role = row
    issued = await issue_session(db, user, tenant, role, meta, family_id=token.family_id)
    new_id = (
        await db.execute(
            select(RefreshToken.id).where(RefreshToken.token_hash == hash_token(issued.refresh_token))
        )
    ).scalar_one()
    token.revoked_at = now
    token.replaced_by_id = new_id
    await db.commit()
    return issued


async def logout(db: AsyncSession, raw_refresh_token: str, meta: RequestMeta) -> uuid.UUID | None:
    token = (
        await db.execute(
            select(RefreshToken)
            .where(RefreshToken.token_hash == hash_token(raw_refresh_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        return None
    await _revoke_family(db, token.family_id)
    await record_audit_event(db, "auth.logout", user_id=token.user_id, tenant_id=token.tenant_id, meta=meta)
    await db.commit()
    return token.user_id


async def logout_all(db: AsyncSession, redis: Redis | None, user: User, meta: RequestMeta) -> None:
    await _revoke_user_refresh_tokens(db, user.id)
    await revoke_all_for_user(redis, str(user.id))
    await record_audit_event(db, "auth.logout_all", user_id=user.id, meta=meta)
    await db.commit()


async def list_sessions(db: AsyncSession, user_id: uuid.UUID, current_family: uuid.UUID | None) -> list[dict]:
    rows = await db.execute(
        select(RefreshToken, Tenant.name)
        .join(Tenant, Tenant.id == RefreshToken.tenant_id)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > _now(),
        )
        .order_by(RefreshToken.created_at.desc())
    )
    return [
        {
            "id": t.family_id,
            "tenant_name": tenant_name,
            "user_agent": t.user_agent,
            "ip_address": t.ip_address,
            "last_active_at": t.created_at,
            "expires_at": t.expires_at,
            "current": current_family == t.family_id,
        }
        for t, tenant_name in rows.all()
    ]


async def family_for_refresh_token(db: AsyncSession, raw: str | None) -> uuid.UUID | None:
    if not raw:
        return None
    return (
        await db.execute(select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_token(raw)))
    ).scalar_one_or_none()


async def revoke_session(db: AsyncSession, user: User, family_id: uuid.UUID, meta: RequestMeta) -> None:
    exists = (
        await db.execute(
            select(RefreshToken.id).where(
                RefreshToken.user_id == user.id, RefreshToken.family_id == family_id
            )
        )
    ).first()
    if not exists:
        raise DomainError("Session not found.", status_code=404)
    await _revoke_family(db, family_id)
    await record_audit_event(
        db, "auth.session_revoked", user_id=user.id, meta=meta, details={"session_id": str(family_id)}
    )
    await db.commit()


# --------------------------------------------------------------------------- passwords
async def change_password(
    db: AsyncSession,
    redis: Redis | None,
    user: User,
    tenant_id: uuid.UUID,
    current_password: str,
    new_password: str,
    meta: RequestMeta,
) -> IssuedTokens:
    """Policy: changing the password signs out every session, then issues a fresh
    session for the caller so they stay signed in on this device."""
    if not verify_password(current_password, user.password_hash):
        raise AuthenticationError("Current password is incorrect.")
    if verify_password(new_password, user.password_hash):
        raise DomainError("New password must be different from the current password.")
    user.password_hash = hash_password(new_password)
    await _revoke_user_refresh_tokens(db, user.id)
    await revoke_all_for_user(redis, str(user.id))
    await record_audit_event(db, "auth.password_changed", user_id=user.id, tenant_id=tenant_id, meta=meta)
    match = [m for m in await _active_memberships(db, user.id) if m[0].id == tenant_id]
    if not match:
        await db.commit()
        raise AuthenticationError("Active tenant membership required.")
    tenant, _, role = match[0]
    tokens = await issue_session(db, user, tenant, role, meta)
    await db.commit()
    return tokens


async def request_password_reset(db: AsyncSession, email: str, meta: RequestMeta) -> tuple[str, str] | None:
    user = (await db.execute(select(User).where(User.email == email.strip().lower()))).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    now = _now()
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)  # only the newest link works
    )
    raw = generate_token()
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(raw),
            expires_at=now + timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES),
        )
    )
    await record_audit_event(db, "auth.password_reset_requested", user_id=user.id, meta=meta)
    await db.commit()
    return user.email, raw


async def reset_password(
    db: AsyncSession, redis: Redis | None, raw_token: str, new_password: str, meta: RequestMeta
) -> None:
    record = (
        await db.execute(
            select(PasswordResetToken)
            .where(PasswordResetToken.token_hash == hash_token(raw_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    now = _now()
    if record is None or record.used_at is not None or record.expires_at <= now:
        raise DomainError("Invalid or expired password reset link.")
    user = await db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise DomainError("Invalid or expired password reset link.")
    user.password_hash = hash_password(new_password)
    # Proving control of the mailbox also proves the email address.
    user.is_email_verified = True
    record.used_at = now
    await _revoke_user_refresh_tokens(db, user.id)
    await revoke_all_for_user(redis, str(user.id))
    await record_audit_event(db, "auth.password_reset_completed", user_id=user.id, meta=meta)
    await db.commit()
