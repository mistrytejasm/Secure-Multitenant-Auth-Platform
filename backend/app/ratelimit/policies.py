"""Rate-limit policies and their FastAPI enforcement.

A *policy* says which algorithm protects an operation, what the key is scoped
to (IP, user, tenant, API key), and what happens when Redis is unavailable.

Failure policy (documented in ``docs/RATE_LIMITING_AND_REDIS.md``):

* ``fail_open``  - general API traffic, uploads, batch creation. Losing the
  limiter briefly is better than taking the product down; the durable
  PostgreSQL quotas (storage, tokens) still apply.
* ``fail_closed`` - LLM queries and the LLM concurrency semaphore. These call
  paid/limited providers; without the shared limiter one tenant could exhaust
  the provider quota for everyone, so we return 503 instead.

In ``APP_ENV=development`` everything fails open so the app runs without Redis.
"""

import logging
import math
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Literal

import anyio
from fastapi import Request, Response

from app.core.config import settings
from app.core.exceptions import RateLimitedError, ServiceUnavailableError
from app.core.metrics import rate_limit_rejections
from app.ratelimit.algorithms import Limiters, LimitResult

logger = logging.getLogger(__name__)

Scope = Literal["ip", "user", "tenant", "api_key"]


@dataclass(frozen=True)
class Policy:
    """One limit applied to one scope."""

    name: str
    algorithm: Literal["token_bucket", "sliding_window"]
    scope: Scope
    limit: int  # capacity for token bucket, max requests for sliding window
    window_seconds: int = 60  # sliding window only
    refill_per_sec: float = 1.0  # token bucket only
    fail_mode: Literal["open", "closed"] = "open"


def policies() -> dict[str, list[Policy]]:
    """Policy table, read from settings each call so tests can override settings."""
    s = settings
    api = [
        Policy(
            "api_user",
            "token_bucket",
            "user",
            s.RL_API_USER_CAPACITY,
            refill_per_sec=s.RL_API_USER_REFILL_PER_SEC,
        ),
        Policy(
            "api_ip", "token_bucket", "ip", s.RL_API_IP_CAPACITY, refill_per_sec=s.RL_API_IP_REFILL_PER_SEC
        ),
    ]
    return {
        "api": api,
        "query": [
            *api,
            Policy(
                "query_user", "sliding_window", "user", s.RL_QUERY_USER_PER_MINUTE, 60, fail_mode="closed"
            ),
            Policy(
                "query_tenant",
                "sliding_window",
                "tenant",
                s.RL_QUERY_TENANT_PER_MINUTE,
                60,
                fail_mode="closed",
            ),
        ],
        "upload": [
            *api,
            Policy("upload_user", "sliding_window", "user", s.RL_UPLOAD_USER_PER_MINUTE, 60),
        ],
        "batch": [
            *api,
            Policy("batch_tenant", "sliding_window", "tenant", s.RL_BATCH_TENANT_PER_HOUR, 3600),
        ],
    }


def _scope_key(scope: Scope, request: Request, ctx) -> str:
    if scope == "ip":
        return f"ip:{request.client.host if request.client else 'unknown'}"
    if scope == "tenant":
        return f"tenant:{ctx.tenant.id}"
    if scope == "api_key" or (scope == "user" and ctx.user is None):
        return f"apikey:{ctx.api_key.id}"
    return f"user:{ctx.user.id}"


def get_limiters(request: Request) -> Limiters | None:
    """Return the process-wide :class:`Limiters`, created lazily on first use."""
    limiters = getattr(request.app.state, "limiters", None)
    redis = getattr(request.app.state, "redis", None)
    if limiters is None and redis is not None:
        limiters = Limiters(redis)
        request.app.state.limiters = limiters
    return limiters


async def check_policy(limiters: Limiters, policy: Policy, key: str) -> LimitResult:
    full_key = f"{policy.name}:{key}"
    if policy.algorithm == "token_bucket":
        return await limiters.token_bucket(full_key, policy.limit, policy.refill_per_sec)
    return await limiters.sliding_window(full_key, policy.limit, policy.window_seconds)


def _handle_redis_failure(policy: Policy, exc: Exception) -> None:
    logger.warning(
        "Rate limiter unavailable",
        extra={"policy": policy.name, "fail_mode": policy.fail_mode, "error": type(exc).__name__},
    )
    if policy.fail_mode == "closed" and settings.APP_ENV != "development":
        raise ServiceUnavailableError("Service temporarily unavailable. Please retry shortly.") from None


async def enforce(group: str, request: Request, response: Response | None, ctx) -> None:
    """Apply every policy of ``group``; raise 429 on the first rejection.

    Sets ``X-RateLimit-Limit`` / ``X-RateLimit-Remaining`` for the tightest
    policy on success and ``Retry-After`` (seconds, rounded up) on rejection.
    """
    if not settings.RATE_LIMIT_ENABLED:
        return
    limiters = get_limiters(request)
    tightest: tuple[Policy, LimitResult] | None = None
    for policy in policies()[group]:
        if policy.scope == "user" and ctx is None:
            continue
        try:
            if limiters is None:
                raise RuntimeError("Redis not configured")
            result = await check_policy(limiters, policy, _scope_key(policy.scope, request, ctx))
        except (RateLimitedError, ServiceUnavailableError):
            raise
        except Exception as exc:
            _handle_redis_failure(policy, exc)
            continue
        if not result.allowed:
            rate_limit_rejections.add(1, {"policy": policy.name})
            retry_after = max(1, math.ceil(result.retry_after_ms / 1000))
            raise RateLimitedError(
                "Too many requests. Please slow down.",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(policy.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Policy": policy.name,
                },
            )
        if tightest is None or result.remaining < tightest[1].remaining:
            tightest = (policy, result)
    if response is not None and tightest is not None:
        response.headers["X-RateLimit-Limit"] = str(tightest[0].limit)
        response.headers["X-RateLimit-Remaining"] = str(tightest[1].remaining)


@asynccontextmanager
async def concurrency_slot(
    request_or_app, tenant_id: uuid.UUID, user_id: uuid.UUID | None, lease_seconds: int = 300
):
    """Hold one LLM concurrency slot per tenant and per user for the block's duration.

    Usage::

        async with concurrency_slot(request, ctx.tenant.id, ctx.user.id):
            ... call the LLM ...

    Raises :class:`RateLimitedError` when either limit is full. Fails closed
    (503) when Redis is down outside development. The slot is released in
    ``finally`` - including on client disconnect / cancellation - and leases
    expire after ``lease_seconds`` if the process crashes.
    """
    app = getattr(request_or_app, "app", request_or_app)
    redis = getattr(app.state, "redis", None)
    if not settings.RATE_LIMIT_ENABLED or redis is None:
        yield
        return
    limiters = getattr(app.state, "limiters", None) or Limiters(redis)
    app.state.limiters = limiters
    lease = uuid.uuid4().hex
    keys = [(f"llm:tenant:{tenant_id}", settings.RL_LLM_CONCURRENT_PER_TENANT)]
    if user_id is not None:
        keys.append((f"llm:user:{user_id}", settings.RL_LLM_CONCURRENT_PER_USER))
    acquired: list[str] = []
    try:
        try:
            for key, limit in keys:
                if not await limiters.acquire(key, limit, lease, lease_seconds):
                    rate_limit_rejections.add(1, {"policy": "llm_concurrency"})
                    raise RateLimitedError(
                        "Too many questions are being answered at once. Please retry shortly.",
                        headers={"Retry-After": "2"},
                    )
                acquired.append(key)
        except RateLimitedError:
            raise
        except Exception as exc:
            if settings.APP_ENV != "development":
                logger.warning(
                    "Concurrency limiter unavailable; failing closed", extra={"error": type(exc).__name__}
                )
                raise ServiceUnavailableError(
                    "Service temporarily unavailable. Please retry shortly."
                ) from None
        yield
    finally:
        # Shielded: on client disconnect the surrounding task is being cancelled,
        # and an unshielded await here would be cancelled too (leaking the slot
        # until its lease expires).
        with anyio.CancelScope(shield=True):
            for key in acquired:
                try:
                    await limiters.release(key, lease)
                except Exception:  # noqa: S110  # nosec B110 - lease expiry is the safety net
                    pass
