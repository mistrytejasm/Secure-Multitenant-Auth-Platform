"""Redis-backed access-token revocation.

* ``revoked:jti:{jti}``     - a single access token (logout), TTL = remaining lifetime.
* ``revoked:user:{user_id}`` - epoch seconds; every access token for the user
  issued before it is rejected (logout-all, password change/reset).
* ``mfa:used:{user_id}:{code}`` - TOTP replay protection.
"""

import logging
import time

from fastapi import HTTPException, status
from redis.asyncio import Redis

from app.core.config import settings

logger = logging.getLogger(__name__)
_ACCESS_TTL = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60 + 60


def _unavailable(exc: Exception) -> None:
    if settings.is_production:
        logger.error("Token store unavailable; failing closed")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service temporarily unavailable.") from exc
    logger.warning("Token store unavailable; skipping revocation check (non-production)")


async def revoke_jti(redis: Redis | None, jti: str, exp: int) -> None:
    if redis is None:
        return
    ttl = max(int(exp - time.time()), 1)
    try:
        await redis.set(f"revoked:jti:{jti}", "1", ex=ttl)
    except Exception as exc:
        _unavailable(exc)


async def revoke_all_for_user(redis: Redis | None, user_id: str) -> None:
    if redis is None:
        return
    try:
        await redis.set(f"revoked:user:{user_id}", str(int(time.time())), ex=_ACCESS_TTL)
    except Exception as exc:
        _unavailable(exc)


async def is_access_token_revoked(redis: Redis | None, payload: dict) -> bool:
    if redis is None:
        return False
    try:
        if await redis.exists(f"revoked:jti:{payload['jti']}"):
            return True
        cutoff = await redis.get(f"revoked:user:{payload['sub']}")
        return bool(cutoff and int(payload["iat"]) < int(cutoff))
    except Exception as exc:
        _unavailable(exc)
        return False


async def consume_once(redis: Redis | None, key: str, ttl: int) -> bool:
    """Atomically mark ``key`` as used. Returns False if it was already used."""
    if redis is None:
        return True
    try:
        return bool(await redis.set(key, "1", ex=ttl, nx=True))
    except Exception as exc:
        _unavailable(exc)
        return True
