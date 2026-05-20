"""Vault dynamic secrets, tenant CRUD, token denylist (Phase 4 deepening)."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_backends_listed(admin: APIClient):
    out = await admin.get("/api/auth/secrets/backends")
    families = {b["family"] for b in out["backends"]}
    assert "db" in families or "kv" in families


@pytest.mark.asyncio
async def test_db_lease_lifecycle(admin: APIClient):
    issued = await admin.post(
        "/api/auth/secrets/lease",
        json_body={"family": "db", "role": "app-readonly", "ttl_seconds": 600},
    )
    assert issued["backend"] == "db"
    assert issued["role"] == "app-readonly"
    assert "data" in issued
    lease_id = issued["lease_id"]
    try:
        listed = await admin.get("/api/auth/secrets/leases")
        assert any(l["lease_id"] == lease_id for l in listed["leases"])
    finally:
        revoked = await admin.delete(f"/api/auth/secrets/leases/{lease_id}")
        assert revoked.get("revoked") == lease_id


@pytest.mark.asyncio
async def test_kv_read_returns_payload(admin: APIClient):
    issued = await admin.post(
        "/api/auth/secrets/lease",
        json_body={"family": "kv", "role": "github-app/private-key"},
    )
    assert issued["backend"] == "kv"
    # Either real KV data or the mock _demo flag is acceptable.
    assert "data" in issued
    await admin.delete(f"/api/auth/secrets/leases/{issued['lease_id']}")


@pytest.mark.asyncio
async def test_unknown_family_rejected(admin: APIClient):
    r = await admin.request(
        "POST",
        "/api/auth/secrets/lease",
        json_body={"family": "banana", "role": "x"},
        expect=(400, 422, 500),
    )
    assert r.status_code != 200


@pytest.mark.asyncio
async def test_tenant_crud(admin: APIClient, unique_id: str):
    slug = f"itest-{unique_id[:8]}"
    created = await admin.post(
        "/api/auth/tenants",
        json_body={"slug": slug, "name": "Integration Test Tenant"},
        expect=(200, 201),
    )
    tid = created["id"]
    try:
        listed = await admin.get("/api/auth/tenants")
        assert any(t["slug"] == slug for t in listed["tenants"])
    finally:
        await admin.delete(f"/api/auth/tenants/{tid}")


@pytest.mark.asyncio
async def test_default_tenant_cannot_be_deleted(admin: APIClient):
    listed = await admin.get("/api/auth/tenants")
    default = next(t for t in listed["tenants"] if t["slug"] == "default")
    r = await admin.request(
        "DELETE",
        f"/api/auth/tenants/{default['id']}",
        expect=(400, 422),
    )
    assert r.status_code in (400, 422)


@pytest.mark.asyncio
async def test_token_revoke_lookup(admin: APIClient, unique_id: str):
    fake = f"revoked-{unique_id}"
    await admin.post(
        "/api/auth/admin/tokens/revoke",
        json_body={"user_id": fake, "ttl_seconds": 60},
    )
    out = await admin.get("/api/auth/check_revoked", params={"user_id": fake})
    assert out["revoked"] is True
    out_other = await admin.get(
        "/api/auth/check_revoked",
        params={"user_id": f"not-revoked-{unique_id}"},
    )
    assert out_other["revoked"] is False


@pytest.mark.asyncio
async def test_readonly_cannot_issue_writes(readonly: APIClient):
    """The readonly seed role lacks `secrets.write` so the write-only role refuses."""
    r = await readonly.request(
        "POST",
        "/api/auth/secrets/lease",
        json_body={"family": "aws", "role": "deploy"},
        expect=(401, 403),
    )
    assert r.status_code in (401, 403)
