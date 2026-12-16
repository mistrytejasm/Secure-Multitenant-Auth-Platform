"""Redis fixed-window rate limiting.

Fails open only outside production (so local dev works without Redis);
in production an unavailable Redis rejects the request (fail closed).
"""

import logging

from fastapi import HTTPException, Request, status

from app.core.config import settings

logger = logging.getLogger(__name__)


def client_ip(request: Request) -> str:
    # Uvicorn's --proxy-headers / ProxyHeadersMiddleware rewrites request.client
    # from X-Forwarded-For only for trusted proxies (FORWARDED_ALLOW_IPS), so we
    # never parse the header ourselves.
    return request.client.host if request.client else "unknown"


async def enforce_rate_limit(
    request: Request,
    key: str,
    max_attempts: int,
    window_seconds: int,
) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return
    redis = getattr(request.app.state, "redis", None)
    try:
        if redis is None:
            raise RuntimeError("Redis not configured")
        full_key = f"rl:{key}"
        current = await redis.incr(full_key)
        if current == 1:
            await redis.expire(full_key, window_seconds)
    except Exception:
        if settings.is_production:
            logger.error("Rate limiter unavailable; failing closed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Service temporarily unavailable.",
            ) from None
        return

    if current > max_attempts:
        ttl = await redis.ttl(full_key)
        logger.warning("Rate limit exceeded", extra={"rate_limit_scope": key.split(":")[0]})
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(max(ttl, 1))},
        )


async def reset_rate_limit(request: Request, key: str) -> None:
    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        return
    try:
        await redis.delete(f"rl:{key}")
    except Exception:  # noqa: S110  # nosec B110 - best-effort counter reset
        pass
