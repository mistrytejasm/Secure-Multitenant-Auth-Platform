"""Password hashing, opaque token helpers and JWT encode/decode."""

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from pwdlib import PasswordHash

from app.core.config import settings

TokenType = Literal["access", "mfa_challenge"]

password_hasher = PasswordHash.recommended()  # Argon2id
# Used to equalise timing when the account does not exist (user enumeration).
_DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    if not hashed_password:
        password_hasher.verify(plain_password, _DUMMY_HASH)
        return False
    return password_hasher.verify(plain_password, hashed_password)


def dummy_password_check(plain_password: str) -> None:
    password_hasher.verify(plain_password, _DUMMY_HASH)


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


# Backwards-compatible aliases
generate_verification_token = generate_token


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    """SHA-256 for high-entropy random tokens (never for passwords)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


hash_refresh_token = hash_token


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _encode(claims: dict, expires_in: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {
        **claims,
        "jti": str(uuid.uuid4()),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "iat": now,
        "exp": now + expires_in,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_access_token(user_id: uuid.UUID, tenant_id: uuid.UUID, role: str) -> str:
    # Role is informational only: authorization always re-reads server-side state.
    return _encode(
        {"sub": str(user_id), "tid": str(tenant_id), "role": role, "type": "access"},
        timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


def create_mfa_challenge_token(user_id: uuid.UUID, tenant_id: uuid.UUID) -> str:
    return _encode(
        {"sub": str(user_id), "tid": str(tenant_id), "type": "mfa_challenge"},
        timedelta(seconds=settings.MFA_CHALLENGE_EXPIRE_SECONDS),
    )


_REQUIRED = {
    "access": ["sub", "tid", "role", "type", "jti", "iss", "aud", "iat", "exp"],
    "mfa_challenge": ["sub", "tid", "type", "jti", "iss", "aud", "iat", "exp"],
}


def decode_token(token: str, expected_type: TokenType = "access") -> dict:
    """Decode and fully validate a JWT. Raises ``jwt.InvalidTokenError``."""
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],  # pinned: no alg confusion / "none"
        issuer=settings.JWT_ISSUER,
        audience=settings.JWT_AUDIENCE,
        options={"require": _REQUIRED[expected_type]},
    )
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("Unexpected token type")
    uuid.UUID(payload["sub"])
    uuid.UUID(payload["tid"])
    return payload


def decode_access_token(token: str) -> dict:
    return decode_token(token, "access")
