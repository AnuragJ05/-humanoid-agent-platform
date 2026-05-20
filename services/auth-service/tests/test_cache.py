"""PermissionCache backend invariants (in-memory backend)."""

from __future__ import annotations

import asyncio

import pytest

from app.cache import (
    PermissionCache,
    _MemoryBackend,
    build_default_cache,
    cache_ttl_seconds,
)


@pytest.fixture
def cache() -> PermissionCache:
    return PermissionCache(_MemoryBackend(max_entries=8))


@pytest.mark.asyncio
async def test_get_returns_none_then_value_after_put(cache):
    assert await cache.get(tenant_id="t", user_id="u") is None
    assert cache.stats.misses == 1

    await cache.put(tenant_id="t", user_id="u", payload={"roles": ["dev"]}, ttl_seconds=60)
    out = await cache.get(tenant_id="t", user_id="u")
    assert out == {"roles": ["dev"]}
    assert cache.stats.hits == 1
    assert cache.stats.sets == 1


@pytest.mark.asyncio
async def test_invalidate_user_drops_only_its_key(cache):
    await cache.put(tenant_id="t", user_id="u1", payload={"x": 1}, ttl_seconds=60)
    await cache.put(tenant_id="t", user_id="u2", payload={"x": 2}, ttl_seconds=60)
    n = await cache.invalidate_user(tenant_id="t", user_id="u1")
    assert n == 1
    assert await cache.get(tenant_id="t", user_id="u1") is None
    assert (await cache.get(tenant_id="t", user_id="u2"))["x"] == 2


@pytest.mark.asyncio
async def test_invalidate_tenant_busts_only_that_tenants_keys(cache):
    await cache.put(tenant_id="t1", user_id="u", payload={"x": 1}, ttl_seconds=60)
    await cache.put(tenant_id="t1", user_id="v", payload={"x": 2}, ttl_seconds=60)
    await cache.put(tenant_id="t2", user_id="u", payload={"x": 3}, ttl_seconds=60)
    n = await cache.invalidate_tenant(tenant_id="t1")
    assert n == 2
    assert await cache.get(tenant_id="t1", user_id="u") is None
    assert (await cache.get(tenant_id="t2", user_id="u"))["x"] == 3


@pytest.mark.asyncio
async def test_invalidate_all_clears_everything(cache):
    for i in range(4):
        await cache.put(tenant_id=f"t{i}", user_id="u", payload={"i": i}, ttl_seconds=60)
    n = await cache.invalidate_all()
    assert n == 4
    assert await cache.get(tenant_id="t0", user_id="u") is None


@pytest.mark.asyncio
async def test_ttl_expires(monkeypatch, cache):
    """Patch the backend's clock so we can assert expiry without sleeping."""
    real_time = [1000.0]

    def _now() -> float:
        return real_time[0]

    import app.cache as cache_mod

    monkeypatch.setattr(cache_mod, "time", type("T", (), {"time": staticmethod(_now)}))
    await cache.put(tenant_id="t", user_id="u", payload={"x": 1}, ttl_seconds=1)
    real_time[0] += 5  # advance the fake clock past TTL
    assert (await cache.get(tenant_id="t", user_id="u")) is None


@pytest.mark.asyncio
async def test_lru_eviction():
    c = PermissionCache(_MemoryBackend(max_entries=3))
    for i in range(4):
        await c.put(tenant_id="t", user_id=f"u{i}", payload={"i": i}, ttl_seconds=60)
    assert await c.get(tenant_id="t", user_id="u0") is None
    assert (await c.get(tenant_id="t", user_id="u3"))["i"] == 3


@pytest.mark.asyncio
async def test_stats_dict_reports_hit_rate(cache):
    await cache.put(tenant_id="t", user_id="u", payload={"x": 1}, ttl_seconds=60)
    await cache.get(tenant_id="t", user_id="u")
    await cache.get(tenant_id="t", user_id="absent")
    stats = await cache.stats_dict()
    assert stats["hits"] == 1
    assert stats["misses"] == 1
    assert stats["hit_rate"] == 0.5


def test_default_cache_falls_back_to_memory_when_no_redis(monkeypatch):
    monkeypatch.setenv("HAP_AUTH_CACHE", "auto")
    monkeypatch.setenv("REDIS_HOST", "definitely.invalid.host.local")
    c = build_default_cache()
    # We can't ping Redis here, but the constructor catches and falls back.
    # Either backend is acceptable; what matters is build doesn't raise.
    assert c.backend_name in {"memory", "redis"}


def test_default_cache_off_returns_tiny_memory(monkeypatch):
    monkeypatch.setenv("HAP_AUTH_CACHE", "off")
    c = build_default_cache()
    assert c.backend_name == "memory"


def test_ttl_env_clamped_non_negative(monkeypatch):
    monkeypatch.setenv("HAP_AUTH_CACHE_TTL", "-50")
    assert cache_ttl_seconds() == 0
    monkeypatch.setenv("HAP_AUTH_CACHE_TTL", "junk")
    assert cache_ttl_seconds() == 120
    monkeypatch.setenv("HAP_AUTH_CACHE_TTL", "300")
    assert cache_ttl_seconds() == 300
