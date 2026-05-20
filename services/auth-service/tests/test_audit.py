"""AuditHook fires-and-forgets without raising and tolerates upstream errors."""

from __future__ import annotations

import asyncio

import pytest

from app.audit import AuditHook


class _PrincipalStub:
    def __init__(self, user_id="u-1", tenant_id="default"):
        self.user_id = user_id
        self.tenant_id = tenant_id
        self.roles = ("admin",)
        self.permissions = frozenset({"*"})
        self.request_id = "r-1"


@pytest.mark.asyncio
async def test_fire_and_forget_swallows_upstream_failure():
    hook = AuditHook()
    try:
        # No hap_shared on the test path -> the inner imports raise -> we
        # expect the helper to swallow the failure silently.
        hook.fire_and_forget(
            principal=_PrincipalStub(),
            action="role.created",
            target="role-1",
            payload={"name": "dev"},
        )
        # Give the background task a tick to attempt and fail.
        await asyncio.sleep(0.05)
    finally:
        await hook.aclose()


@pytest.mark.asyncio
async def test_aclose_is_idempotent():
    hook = AuditHook()
    await hook.aclose()
    await hook.aclose()
