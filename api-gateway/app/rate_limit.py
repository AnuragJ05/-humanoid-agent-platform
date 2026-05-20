"""Per-user / per-IP rate limiting backed by Redis."""

from __future__ import annotations

import time

import redis.asyncio as redis_async
from fastapi import Request

from hap_shared.errors import HAPError
from hap_shared.logging import get_logger

_log = get_logger("hap.gateway.rate_limit")


class RateLimitError(HAPError):
    status_code = 429
    code = "hap.rate_limited"


class TokenBucket:
    """Sliding-window-ish token bucket using Redis EVAL."""

    LUA = """
    local key = KEYS[1]
    local now = tonumber(ARGV[1])
    local capacity = tonumber(ARGV[2])
    local refill_per_sec = tonumber(ARGV[3])
    local data = redis.call("HMGET", key, "tokens", "ts")
    local tokens = tonumber(data[1]) or capacity
    local ts = tonumber(data[2]) or now
    local elapsed = math.max(0, now - ts)
    tokens = math.min(capacity, tokens + elapsed * refill_per_sec)
    if tokens < 1 then
      redis.call("HMSET", key, "tokens", tokens, "ts", now)
      redis.call("EXPIRE", key, 60)
      return 0
    end
    tokens = tokens - 1
    redis.call("HMSET", key, "tokens", tokens, "ts", now)
    redis.call("EXPIRE", key, 60)
    return 1
    """

    def __init__(self, redis_url: str, *, per_minute: int) -> None:
        self._redis = redis_async.from_url(redis_url, decode_responses=True)
        self._capacity = per_minute
        self._refill = per_minute / 60.0
        self._sha: str | None = None

    async def aclose(self) -> None:
        await self._redis.aclose()

    async def _ensure_script(self) -> str:
        if not self._sha:
            self._sha = await self._redis.script_load(self.LUA)
        return self._sha

    async def allow(self, key: str) -> None:
        sha = await self._ensure_script()
        now = time.time()
        ok = await self._redis.evalsha(sha, 1, key, now, self._capacity, self._refill)
        if int(ok) == 0:
            raise RateLimitError("Rate limit exceeded", details={"limit": self._capacity})

    @staticmethod
    def key_for(request: Request, user_id: str | None) -> str:
        ident = user_id or (request.client.host if request.client else "anon")
        return f"hap:ratelimit:{ident}"
