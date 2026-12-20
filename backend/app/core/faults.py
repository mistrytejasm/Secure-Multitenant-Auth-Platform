"""Fault injection for failure testing ("chaos") - never active in production.

Real failures (Ollama crashed, Qdrant restarting, a network blip) are hard to
reproduce on demand. Fault points let tests make a specific step fail a
specific number of times, on the *real* running workers, and then assert the
system recovers correctly.

Arming a fault (tests, or ``python -m app.core.faults arm embed.call transient 2``)::

    SET fault:embed.call:count 2      # fail the next 2 times
    SET fault:embed.call:kind  transient | permanent

Fault points used in the code:

    upload.verify        batch completion: object verification
    stage.<name>         start of a pipeline stage (validate/extract/chunk/embed/index)
    embed.call           after the embedding model returned, before the checkpoint is saved
    qdrant.upsert        before vectors are written to Qdrant
    index.after_upsert   AFTER Qdrant has the points, BEFORE PostgreSQL marks the
                         document COMPLETED (the classic "two stores disagree" window)
    delete.qdrant        document cleanup, before Qdrant points are removed

Guard rails: ``FAULT_INJECTION_ENABLED`` must be true, and the settings
validator refuses it when ``APP_ENV=production``. When disabled, ``maybe_fail``
returns immediately without touching Redis.
"""

import logging
import sys

from app.core.config import settings

logger = logging.getLogger(__name__)
_DECR_IF_POSITIVE = """
local n = tonumber(redis.call('GET', KEYS[1]) or '0')
if n <= 0 then return -1 end
redis.call('DECR', KEYS[1])
return n
"""


class InjectedTransientError(ConnectionError):
    """Looks like a network failure: retried by every retry layer."""


class InjectedPermanentError(Exception):
    """A fault that must not be retried (mapped to PermanentError by callers)."""


async def maybe_fail(point: str, redis) -> None:
    """Raise if a fault is armed for ``point`` (consuming one occurrence)."""
    if not settings.FAULT_INJECTION_ENABLED or redis is None:
        return
    try:
        remaining = await redis.eval(_DECR_IF_POSITIVE, 1, f"fault:{point}:count")
    except Exception:
        return  # fault injection must never cause failures of its own
    if int(remaining) <= 0:
        return
    kind = await redis.get(f"fault:{point}:kind") or "transient"
    kind = kind.decode() if isinstance(kind, bytes) else kind
    logger.warning("Injected fault", extra={"point": point, "kind": kind})
    if kind == "permanent":
        raise InjectedPermanentError(f"injected permanent fault at {point}")
    raise InjectedTransientError(f"injected transient fault at {point}")


async def arm(redis, point: str, kind: str = "transient", count: int = 1) -> None:
    await redis.set(f"fault:{point}:count", count)
    await redis.set(f"fault:{point}:kind", kind)


async def disarm_all(redis) -> None:
    async for key in redis.scan_iter("fault:*"):
        await redis.delete(key)


if __name__ == "__main__":  # pragma: no cover - ops helper
    import asyncio

    from app.core.redis import create_redis_client

    async def _main(argv: list[str]) -> None:
        r = create_redis_client()
        if argv[0] == "arm":
            await arm(
                r, argv[1], argv[2] if len(argv) > 2 else "transient", int(argv[3]) if len(argv) > 3 else 1
            )
        elif argv[0] == "clear":
            await disarm_all(r)
        await r.aclose()

    asyncio.run(_main(sys.argv[1:]))
