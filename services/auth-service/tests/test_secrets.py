"""VaultSecretsManager mock paths + lease ledger."""

from __future__ import annotations

import time

import pytest

from app.lease_ledger import LeaseLedger, LeaseRecord, _MemoryBackend
from app.secrets import (
    BackendDeclaration,
    VaultSecretsManager,
    declared_backends,
)


@pytest.fixture(autouse=True)
def _no_vault(monkeypatch):
    """Force the mock path: clear Vault env so `_vault_enabled()` returns False."""
    monkeypatch.delenv("VAULT_ADDR", raising=False)
    monkeypatch.delenv("VAULT_TOKEN", raising=False)
    monkeypatch.delenv("HAP_USE_VAULT_TRANSIT", raising=False)


@pytest.fixture
def manager() -> VaultSecretsManager:
    return VaultSecretsManager()


@pytest.mark.asyncio
async def test_db_creds_mock_has_user_and_password(manager):
    lease = await manager.issue(family="db", role="app-readonly")
    assert lease.live is False
    assert lease.backend == "db"
    assert "username" in lease.data and "password" in lease.data
    assert lease.lease_id.startswith("mock-db-app-readonly")
    assert lease.ttl_seconds > 0


@pytest.mark.asyncio
async def test_aws_creds_mock_has_access_key(manager):
    lease = await manager.issue(family="aws", role="deploy", ttl_seconds=300)
    assert lease.live is False
    assert lease.backend == "aws"
    assert lease.data["access_key"].startswith("AKIA")
    assert lease.ttl_seconds == 300


@pytest.mark.asyncio
async def test_kv_read_mock_returns_demo_payload(manager):
    lease = await manager.issue(family="kv", role="github-app/private-key")
    assert lease.live is False
    assert lease.backend == "kv"
    assert lease.data.get("_demo") is True


@pytest.mark.asyncio
async def test_unknown_family_raises(manager):
    with pytest.raises(ValueError):
        await manager.issue(family="banana", role="x")


@pytest.mark.asyncio
async def test_revoke_mock_lease_returns_true(manager):
    lease = await manager.issue(family="db", role="app-readonly")
    ok = await manager.revoke(lease.lease_id)
    assert ok is True


@pytest.mark.asyncio
async def test_revoke_unknown_live_lease_when_vault_off_returns_false(manager):
    ok = await manager.revoke("not-mock-x-y-z")
    assert ok is False  # Vault disabled, can't actually call revoke


def test_declared_backends_default_set_present():
    items = declared_backends()
    families = {(b.family, b.role) for b in items}
    assert ("db", "app-readonly") in families
    assert ("aws", "deploy") in families


def test_declared_backends_env_override(monkeypatch):
    monkeypatch.setenv(
        "HAP_VAULT_BACKENDS_JSON",
        '[{"family":"db","role":"only-one","description":"d","requires_perm":"secrets.write"}]',
    )
    items = declared_backends()
    assert len(items) == 1
    assert items[0].role == "only-one"
    assert items[0].requires_perm == "secrets.write"


def test_declared_backends_malformed_env_falls_back(monkeypatch):
    monkeypatch.setenv("HAP_VAULT_BACKENDS_JSON", "{not json")
    items = declared_backends()
    assert len(items) >= 2  # falls back to default list


# ── Lease ledger ──────────────────────────────────────────────────────────
def _record(*, lease_id="mock-1", actor="alice", expires_at=None) -> LeaseRecord:
    now = time.time()
    return LeaseRecord(
        lease_id=lease_id,
        backend="db",
        role="app-readonly",
        tenant_id="t1",
        actor_user_id=actor,
        ttl_seconds=900,
        issued_at=now,
        expires_at=expires_at if expires_at is not None else now + 900,
        live=False,
    )


@pytest.mark.asyncio
async def test_ledger_add_and_list_for_tenant_filters_by_actor():
    ledger = LeaseLedger(_MemoryBackend())
    await ledger.add(_record(lease_id="l1", actor="alice"))
    await ledger.add(_record(lease_id="l2", actor="bob"))

    mine = await ledger.list_for_tenant(tenant_id="t1", actor_user_id="alice")
    assert [r.lease_id for r in mine] == ["l1"]

    everyone = await ledger.list_for_tenant(tenant_id="t1")
    assert {r.lease_id for r in everyone} == {"l1", "l2"}


@pytest.mark.asyncio
async def test_ledger_excludes_expired_by_default():
    ledger = LeaseLedger(_MemoryBackend())
    await ledger.add(_record(lease_id="alive"))
    await ledger.add(_record(lease_id="dead", expires_at=time.time() - 60))

    alive = await ledger.list_for_tenant(tenant_id="t1")
    assert {r.lease_id for r in alive} == {"alive"}

    everything = await ledger.list_for_tenant(tenant_id="t1", include_expired=True)
    assert {r.lease_id for r in everything} == {"alive", "dead"}


@pytest.mark.asyncio
async def test_ledger_get_and_remove_roundtrip():
    ledger = LeaseLedger(_MemoryBackend())
    await ledger.add(_record(lease_id="x"))
    rec = await ledger.get(tenant_id="t1", lease_id="x")
    assert rec is not None and rec.lease_id == "x"
    assert await ledger.remove(tenant_id="t1", lease_id="x") is True
    assert await ledger.get(tenant_id="t1", lease_id="x") is None
    assert await ledger.remove(tenant_id="t1", lease_id="x") is False


@pytest.mark.asyncio
async def test_ledger_list_all_walks_every_tenant():
    ledger = LeaseLedger(_MemoryBackend())
    await ledger.add(_record(lease_id="a"))
    rec_other = _record(lease_id="b")
    rec_other.tenant_id = "t2"
    await ledger.add(rec_other)
    rows = await ledger.list_all()
    assert {r.lease_id for r in rows} == {"a", "b"}
