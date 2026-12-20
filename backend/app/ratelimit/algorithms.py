"""Atomic rate-limiting algorithms implemented as Redis Lua scripts.

Why Lua: a limiter must *read* the current state and *write* the new state as
one step. With two separate commands (``GET`` then ``SET``), two API instances
can both read "9 of 10 used" and both allow the request. Redis runs a Lua
script atomically - no other command interleaves - so the check-and-update is
race-free across any number of API instances sharing the same Redis.

Every script uses ``redis.call('TIME')`` (the Redis server clock) rather than
the caller's clock, so API instances with skewed clocks still agree.

Algorithms
----------
* **Token bucket** - smooth request rate with bursts. Used for general API
  traffic per user / IP / API key.
* **Sliding-window counter** - "N per minute/hour" quotas that don't allow the
  2x burst a fixed window permits at a window boundary. Used for RAG queries,
  uploads, batch creation per user/tenant.
* **Fixed window** - simplest; kept for comparison and the legacy auth limiter.
* **Concurrency semaphore** - "at most N in flight" for expensive operations
  (LLM generation). Leases expire so a crashed holder can't leak a slot.
"""

from dataclasses import dataclass

from redis.asyncio import Redis

TOKEN_BUCKET_LUA = """
-- KEYS[1] bucket hash ; ARGV: capacity, refill_per_sec, cost
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local cost = tonumber(ARGV[3])
local t = redis.call('TIME')
local now_ms = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)

local state = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(state[1])
local ts = tonumber(state[2])
if tokens == nil then
  tokens = capacity
  ts = now_ms
end
-- Refill for the time elapsed since the last request, never above capacity.
local elapsed = math.max(0, now_ms - ts)
tokens = math.min(capacity, tokens + (elapsed * rate / 1000))

local allowed = 0
local retry_ms = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry_ms = math.ceil((cost - tokens) * 1000 / rate)
end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'ts', now_ms)
-- Idle buckets disappear once they would be full again anyway.
redis.call('PEXPIRE', KEYS[1], math.ceil(capacity * 1000 / rate) + 1000)
return {allowed, math.floor(tokens), retry_ms}
"""

SLIDING_WINDOW_LUA = """
-- KEYS[1] key prefix ; ARGV: limit, window_seconds, cost
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local cost = tonumber(ARGV[3])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local current = math.floor(now / window)
local cur_key = KEYS[1] .. ':' .. current
local prev_key = KEYS[1] .. ':' .. (current - 1)
local cur_count = tonumber(redis.call('GET', cur_key) or '0')
local prev_count = tonumber(redis.call('GET', prev_key) or '0')
local elapsed = (now - current * window) / window          -- 0..1 into this window
-- Weighted estimate of requests in the last `window` seconds.
local estimate = prev_count * (1 - elapsed) + cur_count

if estimate + cost > limit then
  local retry
  if cur_count + cost > limit then
    -- Must wait for the next window, then for the carried-over weight to decay.
    retry = (1 - elapsed) * window + window * ((cur_count + cost - limit) / math.max(cur_count, 1))
  else
    retry = (estimate + cost - limit) / (prev_count / window)
  end
  return {0, math.floor(estimate), math.ceil(retry * 1000)}
end
redis.call('INCRBY', cur_key, cost)
redis.call('EXPIRE', cur_key, window * 2 + 1)
return {1, math.floor(estimate + cost), 0}
"""

FIXED_WINDOW_LUA = """
-- KEYS[1] counter ; ARGV: limit, window_seconds, cost
local count = redis.call('INCRBY', KEYS[1], tonumber(ARGV[3]))
if count == tonumber(ARGV[3]) then
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))
end
local ttl = redis.call('PTTL', KEYS[1])
if count > tonumber(ARGV[1]) then
  return {0, count, ttl}
end
return {1, count, 0}
"""

SEMAPHORE_ACQUIRE_LUA = """
-- KEYS[1] zset of leases ; ARGV: limit, lease_ms, lease_id
local t = redis.call('TIME')
local now_ms = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
-- Drop leases whose holder died without releasing.
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now_ms)
local held = redis.call('ZCARD', KEYS[1])
if held < tonumber(ARGV[1]) then
  redis.call('ZADD', KEYS[1], now_ms + tonumber(ARGV[2]), ARGV[3])
  redis.call('PEXPIRE', KEYS[1], tonumber(ARGV[2]) + 1000)
  return {1, held + 1}
end
return {0, held}
"""


@dataclass(frozen=True)
class LimitResult:
    """Outcome of one limiter check.

    Attributes:
        allowed: whether the request may proceed.
        remaining: tokens/requests left (best effort, for headers).
        retry_after_ms: how long until a retry could succeed (0 when allowed).
    """

    allowed: bool
    remaining: int
    retry_after_ms: int


class Limiters:
    """Registers the scripts once per Redis client and exposes typed calls.

    ``register_script`` uses ``EVALSHA`` with automatic ``SCRIPT LOAD`` on
    ``NOSCRIPT``, so scripts survive a Redis restart.
    """

    def __init__(self, redis: Redis) -> None:
        self.redis = redis
        self._token_bucket = redis.register_script(TOKEN_BUCKET_LUA)
        self._sliding = redis.register_script(SLIDING_WINDOW_LUA)
        self._fixed = redis.register_script(FIXED_WINDOW_LUA)
        self._sem_acquire = redis.register_script(SEMAPHORE_ACQUIRE_LUA)

    async def token_bucket(
        self, key: str, capacity: int, refill_per_sec: float, cost: int = 1
    ) -> LimitResult:
        allowed, remaining, retry = await self._token_bucket(
            keys=[f"rl:tb:{key}"], args=[capacity, refill_per_sec, cost]
        )
        return LimitResult(bool(allowed), int(remaining), int(retry))

    async def sliding_window(self, key: str, limit: int, window_seconds: int, cost: int = 1) -> LimitResult:
        allowed, count, retry = await self._sliding(keys=[f"rl:sw:{key}"], args=[limit, window_seconds, cost])
        return LimitResult(bool(allowed), max(0, limit - int(count)), int(retry))

    async def fixed_window(self, key: str, limit: int, window_seconds: int, cost: int = 1) -> LimitResult:
        allowed, count, retry = await self._fixed(keys=[f"rl:fw:{key}"], args=[limit, window_seconds, cost])
        return LimitResult(bool(allowed), max(0, limit - int(count)), int(retry))

    async def acquire(self, key: str, limit: int, lease_id: str, lease_seconds: int = 300) -> bool:
        """Take one of ``limit`` concurrent slots. Pair with :meth:`release`."""
        ok, _ = await self._sem_acquire(keys=[f"rl:sem:{key}"], args=[limit, lease_seconds * 1000, lease_id])
        return bool(ok)

    async def release(self, key: str, lease_id: str) -> None:
        """Give a slot back. Safe to call twice (ZREM of a missing member is a no-op)."""
        await self.redis.zrem(f"rl:sem:{key}", lease_id)
