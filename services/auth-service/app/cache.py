"""Permission cache for /introspect.

Backed by Redis when reachable so multiple auth-service replicas share state;
falls back to an in-process LRU when Redis is unavailable.

Keys are tenant-scoped: `hap:auth:perms:<tenant_uuid>:<user_uuid>`. Mutations
(role permissions, user role bindings) call `invalidate_user(...)` or
`invalidate_role(...)` so the next read sees fresh data.
"""

from __future__ import annotations

import json
import os
import time
from collections import OrderedDict
from dataclasses import dataclass


PREFIX = "hap:auth:perms:"


@dataclass(slots=True)
class CacheStats:
    hits: int = 0
    misses: int = 0
    sets: int = 0
    invalidations: int = 0


class _MemoryBackend:
    name = "memory"

    def __init__(self, *, max_entries: int = 1024) -> None:
        self._max = max_entries
        self._items: OrderedDict[str, tuple[float, str]] = OrderedDict()

    async def get(self, key: str) -> str | None:
        item = self._items.get(key)
        if item is None:
            return None
        expires_at, value = item
        if expires_at and expires_at < time.time():
            self._items.pop(key, None)
            return None
        self._items.move_to_end(key)
        return value

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        expires = time.time() + ttl_seconds if ttl_seconds > 0 else 0.0
        self._items[key] = (expires, value)
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)

    async def delete_many(self, keys: list[str]) -> int:
        n = 0
        for k in keys:
            if self._items.pop(k, None) is not None:
                n += 1
        return n

    async def keys(self, pattern: str) -> list[str]:
        # Pattern is `prefix*` here; we just substring-match the literal prefix.
        prefix = pattern.rstrip("*")
        return [k for k in self._items.keys() if k.startswith(prefix)]


class _RedisBackend:
    name = "redis"

    def __init__(self, *, url: str) -> None:
        import redis.asyncio as redis  # type: ignore[import-not-found]

        self._r = redis.from_url(url, decode_responses=True)

    async def get(self, key: str) -> str | None:
        try:
            return await self._r.get(key)
        except Exception:
            return None

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            await self._r.set(key, value, ex=max(1, ttl_seconds))
        except Exception:
            return

    async def delete_many(self, keys: list[str]) -> int:
        if not keys:
            return 0
        try:
            return int(await self._r.delete(*keys) or 0)
        except Exception:
            return 0

    async def keys(self, pattern: str) -> list[str]:
        try:
            return [k async for k in self._r.scan_iter(pattern)]
        except Exception:
            return []


class PermissionCache:
    def __init__(self, backend) -> None:
        self._backend = backend
        self.stats = CacheStats()

    @property
    def backend_name(self) -> str:
        return getattr(self._backend, "name", "unknown")

    @staticmethod
    def _key(tenant_id: str, user_id: str) -> str:
        return f"{PREFIX}{tenant_id}:{user_id}"

    async def get(self, *, tenant_id: str, user_id: str) -> dict | None:
        raw = await self._backend.get(self._key(tenant_id, user_id))
        if raw is None:
            self.stats.misses += 1
            return None
        try:
            self.stats.hits += 1
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    async def put(self, *, tenant_id: str, user_id: str, payload: dict, ttl_seconds: int) -> None:
        await self._backend.set(self._key(tenant_id, user_id), json.dumps(payload), ttl_seconds)
        self.stats.sets += 1

    async def invalidate_user(self, *, tenant_id: str, user_id: str) -> int:
        n = await self._backend.delete_many([self._key(tenant_id, user_id)])
        self.stats.invalidations += n
        return n

    async def invalidate_tenant(self, *, tenant_id: str) -> int:
        keys = await self._backend.keys(f"{PREFIX}{tenant_id}:*")
        n = await self._backend.delete_many(keys)
        self.stats.invalidations += n
        return n

    async def invalidate_all(self) -> int:
        keys = await self._backend.keys(f"{PREFIX}*")
        n = await self._backend.delete_many(keys)
        self.stats.invalidations += n
        return n

    async def stats_dict(self) -> dict:
        return {
            "backend": self.backend_name,
            "hits": self.stats.hits,
            "misses": self.stats.misses,
            "sets": self.stats.sets,
            "invalidations": self.stats.invalidations,
            "hit_rate": _hit_rate(self.stats),
        }


def _hit_rate(s: CacheStats) -> float:
    total = s.hits + s.misses
    return round(s.hits / total, 4) if total else 0.0


def build_default_cache() -> PermissionCache:
    backend_name = (os.getenv("HAP_AUTH_CACHE") or "auto").strip().lower()
    if backend_name == "off":
        # A "memory" cache with size 0 would be cleaner, but tests + UI both
        # want stats so we just give them a tiny memory cache.
        return PermissionCache(_MemoryBackend(max_entries=1))
    if backend_name in {"redis", "auto"}:
        try:
            return PermissionCache(_RedisBackend(url=_redis_url()))
        except Exception:
            pass
    return PermissionCache(_MemoryBackend())


def cache_ttl_seconds() -> int:
    try:
        return max(0, int(os.getenv("HAP_AUTH_CACHE_TTL", "120")))
    except ValueError:
        return 120


def _redis_url() -> str:
    explicit = os.getenv("HAP_AUTH_CACHE_URL")
    if explicit:
        return explicit
    host = os.getenv("REDIS_HOST", "redis")
    port = os.getenv("REDIS_PORT", "6379")
    return f"redis://{host}:{port}/0"


__all__ = [
    "CacheStats",
    "PermissionCache",
    "build_default_cache",
    "cache_ttl_seconds",
]
