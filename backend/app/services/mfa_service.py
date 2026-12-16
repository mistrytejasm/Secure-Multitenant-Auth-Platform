"""TOTP MFA: enrollment, verification (with replay protection) and recovery codes."""

import base64
import io
import secrets
from datetime import UTC, datetime

import pyotp
import qrcode
import qrcode.image.svg
from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.exceptions import AuthenticationError, DomainError
from app.core.security import hash_token, verify_password
from app.core.token_store import consume_once
from app.models.security_models import MfaMethod, MfaRecoveryCode
from app.models.user import User

ISSUER = "Secure Multi-Tenant Auth"
RECOVERY_CODE_COUNT = 8


def _qr_svg_data_uri(uri: str) -> str:
    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


async def _get_method(db: AsyncSession, user_id) -> MfaMethod | None:
    return (await db.execute(select(MfaMethod).where(MfaMethod.user_id == user_id))).scalar_one_or_none()


async def begin_enrollment(db: AsyncSession, user: User) -> dict:
    if user.mfa_enabled:
        raise DomainError("MFA is already enabled. Disable it before enrolling a new device.")
    secret = pyotp.random_base32()
    method = await _get_method(db, user.id)
    if method is None:
        db.add(MfaMethod(user_id=user.id, method_type="totp", encrypted_secret=encrypt_secret(secret)))
    else:
        method.encrypted_secret = encrypt_secret(secret)
        method.is_verified = False
    await db.flush()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=ISSUER)
    return {"secret": secret, "provisioning_uri": uri, "qr_code": _qr_svg_data_uri(uri)}


async def _verify_totp(redis: Redis | None, user: User, method: MfaMethod, code: str) -> bool:
    code = code.strip().replace(" ", "")
    if not code.isdigit():
        return False
    if not pyotp.TOTP(decrypt_secret(method.encrypted_secret)).verify(code, valid_window=1):
        return False
    # Reject replay of the same code inside its validity window.
    return await consume_once(redis, f"mfa:used:{user.id}:{code}", ttl=120)


async def _new_recovery_codes(db: AsyncSession, user: User) -> list[str]:
    await db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    codes = [f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(RECOVERY_CODE_COUNT)]
    for c in codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=hash_token(c)))
    await db.flush()
    return codes


async def confirm_enrollment(db: AsyncSession, redis: Redis | None, user: User, code: str) -> list[str]:
    method = await _get_method(db, user.id)
    if method is None or user.mfa_enabled:
        raise DomainError("MFA enrollment has not been started.")
    if not await _verify_totp(redis, user, method, code):
        raise DomainError("Invalid authentication code.")
    method.is_verified = True
    user.mfa_enabled = True
    return await _new_recovery_codes(db, user)


async def verify_second_factor(
    db: AsyncSession, redis: Redis | None, user: User, code: str | None, recovery_code: str | None
) -> bool:
    method = await _get_method(db, user.id)
    if method is None or not method.is_verified:
        return False
    if code:
        return await _verify_totp(redis, user, method, code)
    if recovery_code:
        rec = (
            await db.execute(
                select(MfaRecoveryCode)
                .where(
                    MfaRecoveryCode.user_id == user.id,
                    MfaRecoveryCode.code_hash == hash_token(recovery_code.strip().lower()),
                    MfaRecoveryCode.used_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if rec is None:
            return False
        rec.used_at = datetime.now(UTC)  # one-time use
        await db.flush()
        return True
    return False


async def remaining_recovery_codes(db: AsyncSession, user: User) -> int:
    rows = await db.execute(
        select(MfaRecoveryCode.id).where(
            MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None)
        )
    )
    return len(rows.all())


async def _require_password_and_factor(
    db: AsyncSession,
    redis: Redis | None,
    user: User,
    password: str,
    code: str | None,
    recovery_code: str | None,
) -> None:
    if not user.mfa_enabled:
        raise DomainError("MFA is not enabled.")
    if not verify_password(password, user.password_hash):
        raise AuthenticationError("Invalid password.")
    if not await verify_second_factor(db, redis, user, code, recovery_code):
        raise DomainError("Invalid authentication code.")


async def disable(
    db: AsyncSession,
    redis: Redis | None,
    user: User,
    password: str,
    code: str | None,
    recovery_code: str | None,
) -> None:
    await _require_password_and_factor(db, redis, user, password, code, recovery_code)
    user.mfa_enabled = False
    await db.execute(delete(MfaMethod).where(MfaMethod.user_id == user.id))
    await db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    await db.flush()


async def regenerate_recovery_codes(
    db: AsyncSession, redis: Redis | None, user: User, password: str, code: str
) -> list[str]:
    await _require_password_and_factor(db, redis, user, password, code, None)
    return await _new_recovery_codes(db, user)
