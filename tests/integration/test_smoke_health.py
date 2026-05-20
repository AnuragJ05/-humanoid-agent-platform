"""Every service answers /healthz with 200 via the gateway."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


# Every API prefix the gateway proxies. /healthz is mounted by `create_app`
# on every service, so this catches `service down` AND `gateway misrouted`.
SERVICE_PREFIXES = (
    "/api/auth",
    "/api/agent",
    "/api/execution",
    "/api/security",
    "/api/memory",
    "/api/voice",
    "/api/audit",
    "/api/notify",
    "/api/connectors",
)


@pytest.mark.asyncio
async def test_gateway_root_health(admin: APIClient):
    r = await admin.request("GET", "/healthz", expect=(200, 204))
    assert r.status_code in (200, 204)


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", SERVICE_PREFIXES)
async def test_service_health_via_gateway(admin: APIClient, prefix: str):
    """Hit each service's /healthz via the gateway prefix.

    The gateway proxies prefix → upstream root, so /api/auth/healthz lands at
    auth-service /healthz.
    """
    r = await admin.request("GET", f"{prefix}/healthz", expect=(200, 204))
    assert r.status_code in (200, 204)


@pytest.mark.asyncio
async def test_dev_token_resolves_to_admin(admin: APIClient):
    """The dev fast-path mints an admin Principal for `dev.alice.admin`."""
    me = await admin.get("/api/auth/me")
    assert me["user_id"] == "alice"
    # Either has '*' (wildcard) or a deep set including admin caps.
    perms = set(me.get("permissions", []))
    assert "*" in perms or {"admin:roles.read", "admin:users.read"}.issubset(perms)


@pytest.mark.asyncio
async def test_readonly_token_cannot_admin(readonly: APIClient):
    """Defense-in-depth: readonly token cannot even GET admin endpoints."""
    r = await readonly.request("GET", "/api/agent/admin/overview", expect=(401, 403))
    assert r.status_code in (401, 403)
