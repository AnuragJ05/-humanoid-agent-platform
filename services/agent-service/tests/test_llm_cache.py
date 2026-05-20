"""LRU completion cache + key stability."""

from __future__ import annotations

import asyncio

import pytest

from app.domain.llm.cache import LRUCache, NoopCache, build_default_cache, make_cache_key


@pytest.mark.asyncio
async def test_get_returns_none_then_value_after_put():
    c = LRUCache()
    assert await c.get("k") is None
    assert c.stats.misses == 1
    await c.put("k", "v", ttl_seconds=60)
    assert await c.get("k") == "v"
    assert c.stats.hits == 1
    assert c.stats.sets == 1


@pytest.mark.asyncio
async def test_lru_evicts_oldest_when_full():
    c = LRUCache(max_entries=3)
    await c.put("a", "1", 60)
    await c.put("b", "2", 60)
    await c.put("c", "3", 60)
    await c.put("d", "4", 60)
    assert await c.get("a") is None
    assert await c.get("d") == "4"


@pytest.mark.asyncio
async def test_lru_touch_extends_lifetime():
    c = LRUCache(max_entries=3)
    await c.put("a", "1", 60)
    await c.put("b", "2", 60)
    await c.put("c", "3", 60)
    # Touching "a" should keep it alive when "d" pushes "b" out.
    await c.get("a")
    await c.put("d", "4", 60)
    assert await c.get("a") == "1"
    assert await c.get("b") is None


@pytest.mark.asyncio
async def test_clear_resets_state():
    c = LRUCache()
    await c.put("a", "1", 60)
    n = await c.clear()
    assert n == 1
    assert await c.get("a") is None
    assert c.stats.sets == 0


@pytest.mark.asyncio
async def test_zero_ttl_means_never_expires():
    c = LRUCache()
    await c.put("k", "v", ttl_seconds=0)
    await asyncio.sleep(0.05)
    assert await c.get("k") == "v"


@pytest.mark.asyncio
async def test_noop_cache_is_a_no_op():
    c = NoopCache()
    await c.put("k", "v", 60)
    assert await c.get("k") is None
    assert await c.clear() == 0


def test_make_cache_key_is_stable_under_message_field_order():
    msgs1 = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    msgs2 = [{"content": "hi", "role": "user"}, {"content": "hello", "role": "assistant"}]
    assert make_cache_key(model="m", messages=msgs1, json_mode=False) == make_cache_key(
        model="m", messages=msgs2, json_mode=False
    )


def test_make_cache_key_changes_when_json_mode_differs():
    m = [{"role": "user", "content": "hi"}]
    assert make_cache_key(model="m", messages=m, json_mode=True) != make_cache_key(
        model="m", messages=m, json_mode=False
    )


def test_make_cache_key_changes_when_model_differs():
    m = [{"role": "user", "content": "hi"}]
    assert make_cache_key(model="a", messages=m, json_mode=False) != make_cache_key(
        model="b", messages=m, json_mode=False
    )


def test_build_default_cache_off_returns_noop(monkeypatch):
    monkeypatch.setenv("HAP_LLM_CACHE", "off")
    c = build_default_cache()
    assert isinstance(c, NoopCache)


def test_build_default_cache_memory_returns_lru(monkeypatch):
    monkeypatch.setenv("HAP_LLM_CACHE", "memory")
    c = build_default_cache()
    assert isinstance(c, LRUCache)


def test_hit_rate_zero_when_no_calls():
    c = LRUCache()
    assert c.stats.hit_rate() == 0.0
