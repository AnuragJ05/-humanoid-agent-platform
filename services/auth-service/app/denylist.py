"""Token revocation list (denylist).

Two key shapes are supported:

    sub:<user_id>  → revoke ANY bearer for this user (used when an admin
                     disables / deletes a user)
    jti:<jti>      → revoke a specific token by its JWT id

The api-gateway's `authenticate_bearer` dep should consult `is_revoked()`
after JWT validation. To keep the gateway hermetic-test friendly we let
gateways disable the lookup entirely with `HAP_AUTH_DENYLIST=off`.

The denylist is intentionally append-only with TTL — once a token is
expired the entry is harmless (it expires too) so we don't have to track
every issued token, only the revoked ones.
"""

from __future__ import annotations

import os
import time
from collections import OrderedDict
from dataclasses import dataclass


PREFIX = "hap:auth:denylist:"


@dataclass(slots=True)
class DenylistStats:
    sub_revocations: int = 0
    jti_revocations: int = 0
    lookups: int = 0


class _MemoryBackend:
    name = "memory"

    def __init__(self, *, max_entries: int = 4096) -> None:
        self._items: OrderedDict[str, float] = OrderedDict()
        self._max = max_entries

    async def set(self, key: str, ttl_seconds: int) -> None:
        expires = time.time() + max(1, ttl_seconds)
        self._items[key] = expires
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)

    async def exists(self, key: str) -> bool:
        expires = self._items.get(key)
        if expires is None:
            return False
        if expires < time.time():
            self._items.pop(key, None)
            return False
        return True

    async def keys(self, pattern: str) -> list[str]:
        prefix = pattern.rstrip("*")
        return [k for k in self._items.keys() if k.startswith(prefix)]


class _RedisBackend:
    name = "redis"

    def __init__(self, *, url: str) -> None:
        import redis.asyncio as redis  # type: ignore[import-not-found]

        self._r = redis.from_url(url, decode_responses=True)

    async def set(self, key: str, ttl_seconds: int) -> None:
        try:
            await self._r.set(key, "1", ex=max(1, ttl_seconds))
        except Exception:
            return None

    async def exists(self, key: str) -> bool:
        try:
            return bool(await self._r.exists(key))
        except Exception:
            return False

    async def keys(self, pattern: str) -> list[str]:
        try:
            return [k async for k in self._r.scan_iter(pattern)]
        except Exception:
            return []


class TokenDenylist:
    DEFAULT_TTL_SECONDS = 24 * 3600

    def __init__(self, backend) -> None:
        self._backend = backend
        self.stats = DenylistStats()
        self._enabled = (os.getenv("HAP_AUTH_DENYLIST") or "auto").lower() != "off"

    @property
    def backend_name(self) -> str:
        return getattr(self._backend, "name", "unknown")

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def revoke_user(self, user_id: str, *, ttl_seconds: int | None = None) -> None:
        await self._backend.set(
            f"{PREFIX}sub:{user_id}",
            ttl_seconds or self.DEFAULT_TTL_SECONDS,
        )
        self.stats.sub_revocations += 1

    async def revoke_jti(self, jti: str, *, ttl_seconds: int | None = None) -> None:
        await self._backend.set(
            f"{PREFIX}jti:{jti}",
            ttl_seconds or self.DEFAULT_TTL_SECONDS,
        )
        self.stats.jti_revocations += 1

    async def is_revoked(self, *, user_id: str | None = None, jti: str | None = None) -> bool:
        if not self._enabled:
            return False
        self.stats.lookups += 1
        if user_id and await self._backend.exists(f"{PREFIX}sub:{user_id}"):
            return True
        if jti and await self._backend.exists(f"{PREFIX}jti:{jti}"):
            return True
        return False

    async def list(self) -> list[str]:
        keys = await self._backend.keys(f"{PREFIX}*")
        # Trim the prefix so the dashboard sees clean ids.
        return sorted(k[len(PREFIX):] for k in keys)

    async def stats_dict(self) -> dict:
        return {
            "backend": self.backend_name,
            "enabled": self._enabled,
            "sub_revocations": self.stats.sub_revocations,
            "jti_revocations": self.stats.jti_revocations,
            "lookups": self.stats.lookups,
        }


def build_default_denylist() -> TokenDenylist:
    backend = (os.getenv("HAP_AUTH_DENYLIST") or "auto").strip().lower()
    if backend in {"redis", "auto"}:
        try:
            return TokenDenylist(_RedisBackend(url=_redis_url()))
        except Exception:
            pass
    return TokenDenylist(_MemoryBackend())


def _redis_url() -> str:
    explicit = os.getenv("HAP_AUTH_CACHE_URL")
    if explicit:
        return explicit
    host = os.getenv("REDIS_HOST", "redis")
    port = os.getenv("REDIS_PORT", "6379")
    return f"redis://{host}:{port}/0"


__all__ = ["DenylistStats", "TokenDenylist", "build_default_denylist"]
