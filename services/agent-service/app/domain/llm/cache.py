"""Completion cache.

Cuts cost during demos and dev — most goals are repeated and provider replies
are deterministic at low temperature. The key is `(model, sha256(messages,
json_mode))` so toggling json_mode or swapping a single message invalidates.

Two backends, picked by env:
    HAP_LLM_CACHE=memory  (default)  in-process LRU, lost on restart
    HAP_LLM_CACHE=redis              redis-py at REDIS_HOST/REDIS_PORT
    HAP_LLM_CACHE=off                disabled
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    sets: int = 0
    last_reset_at: float = 0.0

    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return (self.hits / total) if total else 0.0


class CompletionCache(Protocol):
    name: str
    stats: CacheStats

    async def get(self, key: str) -> str | None: ...
    async def put(self, key: str, value: str, ttl_seconds: int) -> None: ...
    async def clear(self) -> int: ...


# ─── LRU (in-process) ────────────────────────────────────────────────────
class LRUCache:
    name = "memory"

    def __init__(self, *, max_entries: int = 256) -> None:
        self._max = max_entries
        self._items: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self.stats = CacheStats(last_reset_at=time.time())

    async def get(self, key: str) -> str | None:
        item = self._items.get(key)
        if item is None:
            self.stats.misses += 1
            return None
        expires_at, value = item
        if expires_at and expires_at < time.time():
            self._items.pop(key, None)
            self.stats.misses += 1
            return None
        self._items.move_to_end(key)
        self.stats.hits += 1
        return value

    async def put(self, key: str, value: str, ttl_seconds: int) -> None:
        expires_at = time.time() + ttl_seconds if ttl_seconds > 0 else 0.0
        self._items[key] = (expires_at, value)
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)
        self.stats.sets += 1

    async def clear(self) -> int:
        n = len(self._items)
        self._items.clear()
        self.stats = CacheStats(last_reset_at=time.time())
        return n


# ─── Redis ───────────────────────────────────────────────────────────────
class RedisCache:
    name = "redis"

    def __init__(self, *, url: str, prefix: str = "hap:llm:cache:") -> None:
        import redis.asyncio as redis  # type: ignore[import-not-found]

        self._r = redis.from_url(url, decode_responses=True)
        self._prefix = prefix
        self.stats = CacheStats(last_reset_at=time.time())

    async def get(self, key: str) -> str | None:
        try:
            v = await self._r.get(self._prefix + key)
        except Exception:
            self.stats.misses += 1
            return None
        if v is None:
            self.stats.misses += 1
            return None
        self.stats.hits += 1
        return v

    async def put(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            await self._r.set(self._prefix + key, value, ex=max(1, ttl_seconds))
            self.stats.sets += 1
        except Exception:
            return None

    async def clear(self) -> int:
        try:
            keys = [k async for k in self._r.scan_iter(self._prefix + "*")]
            if keys:
                await self._r.delete(*keys)
            self.stats = CacheStats(last_reset_at=time.time())
            return len(keys)
        except Exception:
            return 0


# ─── disabled ────────────────────────────────────────────────────────────
class NoopCache:
    name = "off"

    def __init__(self) -> None:
        self.stats = CacheStats(last_reset_at=time.time())

    async def get(self, key: str) -> str | None:
        return None

    async def put(self, key: str, value: str, ttl_seconds: int) -> None:
        return None

    async def clear(self) -> int:
        return 0


# ─── helpers + selection ─────────────────────────────────────────────────
def make_cache_key(*, model: str, messages: list[dict], json_mode: bool, extra: dict | None = None) -> str:
    """Stable hash key. Sorts message keys + extras so order doesn't matter."""
    payload = {
        "model": model,
        "json_mode": bool(json_mode),
        "messages": [{"role": m.get("role"), "content": m.get("content")} for m in messages],
        "extra": extra or {},
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def build_default_cache() -> CompletionCache:
    backend = (os.getenv("HAP_LLM_CACHE") or "memory").strip().lower()
    if backend == "off":
        return NoopCache()
    if backend == "redis":
        url = _redis_url()
        try:
            return RedisCache(url=url)
        except Exception:
            return LRUCache()
    return LRUCache(max_entries=int(os.getenv("HAP_LLM_CACHE_MAX", "256")))


def cache_ttl_seconds() -> int:
    try:
        return max(0, int(os.getenv("HAP_LLM_CACHE_TTL", "1800")))
    except ValueError:
        return 1800


def _redis_url() -> str:
    explicit = os.getenv("HAP_LLM_CACHE_URL")
    if explicit:
        return explicit
    host = os.getenv("REDIS_HOST", "redis")
    port = os.getenv("REDIS_PORT", "6379")
    return f"redis://{host}:{port}/0"


__all__ = [
    "CacheStats",
    "CompletionCache",
    "LRUCache",
    "NoopCache",
    "RedisCache",
    "build_default_cache",
    "cache_ttl_seconds",
    "make_cache_key",
]
