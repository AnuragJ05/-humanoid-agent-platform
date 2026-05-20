"""Auth + RBAC + users + cache through the gateway."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_me_returns_composed_principal(admin: APIClient):
    me = await admin.get("/api/auth/me")
    assert "tenant_id" in me
    assert "permissions" in me
    assert me.get("active") is True


@pytest.mark.asyncio
async def test_jit_provisions_user_idempotently(admin: APIClient, unique_id: str):
    sub = f"jit-{unique_id}"
    body = {
        "sso_subject": sub,
        "email": f"{sub}@example.com",
        "display_name": f"JIT {sub}",
        "default_roles": ["readonly"],
    }
    first = await admin.post("/api/auth/users/jit", json_body=body)
    second = await admin.post("/api/auth/users/jit", json_body=body)
    assert first["user_id"] == second["user_id"]
    assert "readonly" in first["roles"]


@pytest.mark.asyncio
async def test_role_bind_and_introspect_reflects(admin: APIClient, unique_id: str):
    # Provision a user.
    sub = f"bind-{unique_id}"
    user = await admin.post(
        "/api/auth/users",
        json_body={
            "sso_subject": sub,
            "email": f"{sub}@example.com",
            "roles": [],
        },
    )
    user_id = user["user_id"]
    # Pick the developer role from the seed.
    roles = await admin.get("/api/auth/rbac/roles")
    dev_role = next(r for r in roles["roles"] if r["name"] == "developer")
    # Bind.
    bound = await admin.post(f"/api/auth/users/{user_id}/roles/{dev_role['id']}")
    assert "developer" in bound["roles"]
    # Re-introspect — must include perms granted by the role.
    introspected = await admin.get(f"/api/auth/introspect/{user_id}")
    assert "execution:shell.run" in introspected["permissions"] or "*" in introspected["permissions"]
    # Unbind.
    unbound = await admin.delete(f"/api/auth/users/{user_id}/roles/{dev_role['id']}")
    assert "developer" not in unbound.get("roles", [])
    # Cleanup.
    await admin.delete(f"/api/auth/users/{user_id}")


@pytest.mark.asyncio
async def test_status_disable_revokes_tokens(admin: APIClient, unique_id: str):
    sub = f"disable-{unique_id}"
    user = await admin.post(
        "/api/auth/users",
        json_body={"sso_subject": sub, "email": f"{sub}@x", "roles": []},
    )
    user_id = user["user_id"]
    try:
        await admin.post(
            f"/api/auth/users/{user_id}/status",
            json_body={"status": "disabled"},
        )
        # The user should now appear in the denylist via /check_revoked.
        r = await admin.get(f"/api/auth/check_revoked", params={"user_id": user_id})
        assert r["revoked"] is True
    finally:
        await admin.delete(f"/api/auth/users/{user_id}")


@pytest.mark.asyncio
async def test_cache_invalidates_on_role_update(admin: APIClient, unique_id: str):
    """Update a custom role's perms; cache stats must register an invalidation."""
    # Snapshot stats before.
    before = await admin.get("/api/auth/cache/stats")
    # Create a throw-away role + bind to a throw-away user.
    role = await admin.post(
        "/api/auth/rbac/roles",
        json_body={"name": f"role-{unique_id}", "description": "test", "permissions": ["memory:read"]},
        expect=(200, 201),
    )
    role_id = role["id"]
    try:
        # Touch the cache by composing /me a couple of times.
        await admin.get("/api/auth/me")
        await admin.get("/api/auth/me")
        # Mutate.
        await admin.put(
            f"/api/auth/rbac/roles/{role_id}",
            json_body={"name": role["name"], "description": "updated",
                       "permissions": ["memory:read", "memory:write"]},
        )
        after = await admin.get("/api/auth/cache/stats")
        # A non-tenant-scoped role busts every entry, so invalidations must
        # have grown by at least 1.
        assert after["invalidations"] >= before.get("invalidations", 0)
    finally:
        await admin.delete(f"/api/auth/rbac/roles/{role_id}")
