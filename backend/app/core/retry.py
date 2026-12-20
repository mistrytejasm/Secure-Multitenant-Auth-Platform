"""Retry with exponential backoff and full jitter, plus the token-usage type.

Exponential backoff: wait 0.5s, 1s, 2s, 4s ... between attempts so a
struggling provider gets breathing room. **Full jitter** picks a random wait
in ``[0, backoff]`` so that 50 workers that failed at the same moment don't
all retry at the same moment again (the "thundering herd").

Only *transient* errors are retried (timeouts, connection errors, HTTP 429
and 5xx). A 400/401/404 will fail the same way every time, so retrying would
only waste quota. A ``Retry-After`` header from the provider is honoured.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

import httpx

logger = logging.getLogger(__name__)
T = TypeVar("T")

RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})


@dataclass
class TokenUsage:
    """Tokens consumed by one model call (what providers bill for)."""

    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


def is_transient(exc: BaseException) -> bool:
    """True for errors worth retrying."""
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS
    return False


def _retry_after_seconds(exc: BaseException) -> float | None:
    if isinstance(exc, httpx.HTTPStatusError):
        value = exc.response.headers.get("retry-after")
        if value:
            try:
                return min(float(value), 60.0)
            except ValueError:
                return None
    return None


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    attempts: int = 4,
    base_delay: float = 0.5,
    max_delay: float = 20.0,
    retry_if: Callable[[BaseException], bool] = is_transient,
    op: str = "call",
) -> T:
    """Run ``fn`` until it succeeds or a non-retryable error / the attempt limit.

    Safe only for idempotent operations (embedding, reranking, a not-yet-started
    LLM call). ``asyncio.CancelledError`` is never retried: cancellation (e.g.
    client disconnect) must propagate immediately.
    """
    for attempt in range(1, attempts + 1):
        try:
            return await fn()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if attempt == attempts or not retry_if(exc):
                raise
            delay = _retry_after_seconds(exc) or random.uniform(  # noqa: S311  # nosec B311 - jitter, not crypto
                0, min(max_delay, base_delay * 2 ** (attempt - 1))
            )  # noqa: S311  # nosec B311 - jitter, not crypto
            logger.warning(
                "Transient failure, retrying",
                extra={"op": op, "attempt": attempt, "delay_s": round(delay, 2), "error": type(exc).__name__},
            )
            await asyncio.sleep(delay)
    raise RuntimeError("unreachable")
