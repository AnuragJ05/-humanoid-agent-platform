"""Per-tenant ledger of issued Vault leases.

Used so the Secrets page can list active leases without re-issuing them and
so an admin can revoke them from the UI. Redis-backed when reachable for
multi-replica auth-service deployments; falls back to a process-local LRU
otherwise.

Records carry the principal that issued them (`actor_user_id`) so we can
filter "mine" vs "everyone in this tenant".
"""

from __future__ import annotations

import json
import os
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from typing import Any


PREFIX = "hap:auth:leases:"


@dataclass(slots=True)
class LeaseRecord:
    lease_id: str
    backend: str
    role: str
    tenant_id: str
    actor_user_id: str
    ttl_seconds: int
    issued_at: float
    expires_at: float
    live: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class _MemoryBackend:
    name = "memory"

    def __init__(self, *, max_entries: int = 512) -> None:
        self._items: OrderedDict[str, str] = OrderedDict()
        self._max = max_entries

    async def hset(self, key: str, field: str, value: str) -> None:
        bucket_key = f"{key}::{field}"
        self._items[bucket_key] = value
        self._items.move_to_end(bucket_key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)

    async def hgetall(self, key: str) -> dict[str, str]:
        prefix = f"{key}::"
        return {k[len(prefix):]: v for k, v in self._items.items() if k.startswith(prefix)}

    async def hdel(self, key: str, field: str) -> int:
        bucket_key = f"{key}::{field}"
        return 1 if self._items.pop(bucket_key, None) is not None else 0

    async def keys(self, pattern: str) -> list[str]:
        prefix = pattern.rstrip("*")
        seen: set[str] = set()
        for k in self._items.keys():
            base = k.split("::", 1)[0]
            if base.startswith(prefix):
                seen.add(base)
        return sorted(seen)


class _RedisBackend:
    name = "redis"

    def __init__(self, *, url: str) -> None:
        import redis.asyncio as redis  # type: ignore[import-not-found]

        self._r = redis.from_url(url, decode_responses=True)

    async def hset(self, key: str, field: str, value: str) -> None:
        try:
            await self._r.hset(key, field, value)
        except Exception:
            return None

    async def hgetall(self, key: str) -> dict[str, str]:
        try:
            return await self._r.hgetall(key) or {}
        except Exception:
            return {}

    async def hdel(self, key: str, field: str) -> int:
        try:
            return int(await self._r.hdel(key, field) or 0)
        except Exception:
            return 0

    async def keys(self, pattern: str) -> list[str]:
        try:
            return [k async for k in self._r.scan_iter(pattern)]
        except Exception:
            return []


class LeaseLedger:
    def __init__(self, backend) -> None:
        self._backend = backend

    @property
    def backend_name(self) -> str:
        return getattr(self._backend, "name", "unknown")

    @staticmethod
    def _tenant_key(tenant_id: str) -> str:
        return f"{PREFIX}{tenant_id}"

    async def add(self, rec: LeaseRecord) -> None:
        await self._backend.hset(
            self._tenant_key(rec.tenant_id),
            rec.lease_id,
            json.dumps(rec.as_dict()),
        )

    async def remove(self, *, tenant_id: str, lease_id: str) -> bool:
        n = await self._backend.hdel(self._tenant_key(tenant_id), lease_id)
        return bool(n)

    async def get(self, *, tenant_id: str, lease_id: str) -> LeaseRecord | None:
        items = await self._backend.hgetall(self._tenant_key(tenant_id))
        raw = items.get(lease_id)
        if not raw:
            return None
        try:
            return LeaseRecord(**json.loads(raw))
        except Exception:
            return None

    async def list_for_tenant(
        self,
        *,
        tenant_id: str,
        actor_user_id: str | None = None,
        include_expired: bool = False,
    ) -> list[LeaseRecord]:
        items = await self._backend.hgetall(self._tenant_key(tenant_id))
        out: list[LeaseRecord] = []
        now = time.time()
        for raw in items.values():
            try:
                rec = LeaseRecord(**json.loads(raw))
            except Exception:
                continue
            if actor_user_id is not None and rec.actor_user_id != actor_user_id:
                continue
            if not include_expired and rec.expires_at and rec.expires_at < now:
                continue
            out.append(rec)
        out.sort(key=lambda r: r.issued_at, reverse=True)
        return out

    async def list_all(self) -> list[LeaseRecord]:
        keys = await self._backend.keys(f"{PREFIX}*")
        out: list[LeaseRecord] = []
        for k in keys:
            tenant_id = k[len(PREFIX):]
            out.extend(await self.list_for_tenant(tenant_id=tenant_id, include_expired=True))
        return out


def build_default_ledger() -> LeaseLedger:
    backend = (os.getenv("HAP_AUTH_LEASE_LEDGER") or "auto").strip().lower()
    if backend in {"redis", "auto"}:
        try:
            return LeaseLedger(_RedisBackend(url=_redis_url()))
        except Exception:
            pass
    return LeaseLedger(_MemoryBackend())


def _redis_url() -> str:
    explicit = os.getenv("HAP_AUTH_CACHE_URL")
    if explicit:
        return explicit
    host = os.getenv("REDIS_HOST", "redis")
    port = os.getenv("REDIS_PORT", "6379")
    return f"redis://{host}:{port}/0"


__all__ = ["LeaseLedger", "LeaseRecord", "build_default_ledger"]
