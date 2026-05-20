"""Token revocation denylist."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.denylist import TokenDenylist, _MemoryBackend, build_default_denylist


@pytest.fixture
def dn() -> TokenDenylist:
    return TokenDenylist(_MemoryBackend())


@pytest.mark.asyncio
async def test_revoke_user_then_lookup(dn):
    assert await dn.is_revoked(user_id="alice") is False
    await dn.revoke_user("alice")
    assert await dn.is_revoked(user_id="alice") is True
    assert await dn.is_revoked(user_id="bob") is False


@pytest.mark.asyncio
async def test_revoke_jti_does_not_match_other_jtis(dn):
    await dn.revoke_jti("jti-1")
    assert await dn.is_revoked(jti="jti-1") is True
    assert await dn.is_revoked(jti="jti-2") is False


@pytest.mark.asyncio
async def test_disabled_denylist_always_returns_false(monkeypatch):
    monkeypatch.setenv("HAP_AUTH_DENYLIST", "off")
    dn = TokenDenylist(_MemoryBackend())
    await dn.revoke_user("alice")
    assert await dn.is_revoked(user_id="alice") is False


@pytest.mark.asyncio
async def test_ttl_expiry_drops_revocation(dn, monkeypatch):
    fake = [1000.0]

    def _now():
        return fake[0]

    monkeypatch.setattr("app.denylist.time.time", _now)
    await dn.revoke_user("alice", ttl_seconds=10)
    assert await dn.is_revoked(user_id="alice") is True
    fake[0] += 60
    assert await dn.is_revoked(user_id="alice") is False


@pytest.mark.asyncio
async def test_stats_count_revocations_and_lookups(dn):
    await dn.revoke_user("a")
    await dn.revoke_user("b")
    await dn.revoke_jti("j1")
    await dn.is_revoked(user_id="a")
    await dn.is_revoked(jti="j1")
    s = await dn.stats_dict()
    assert s["sub_revocations"] == 2
    assert s["jti_revocations"] == 1
    assert s["lookups"] == 2
    assert s["enabled"] is True


@pytest.mark.asyncio
async def test_list_returns_clean_keys(dn):
    await dn.revoke_user("alice")
    await dn.revoke_jti("jti-x")
    keys = await dn.list()
    assert "sub:alice" in keys
    assert "jti:jti-x" in keys


def test_build_default_picks_a_backend(monkeypatch):
    monkeypatch.setenv("HAP_AUTH_DENYLIST", "auto")
    monkeypatch.setenv("REDIS_HOST", "definitely.invalid.host.local")
    dn = build_default_denylist()
    assert dn.backend_name in {"memory", "redis"}
