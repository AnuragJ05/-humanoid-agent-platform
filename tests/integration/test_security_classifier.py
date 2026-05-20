"""Security service: risk classification + ticket issuance."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_classify_safe_read(admin: APIClient):
    out = await admin.post(
        "/api/security/classify",
        json_body={"capability": "memory:read", "args": {"query": "x"}},
    )
    assert out["level"] == "safe"
    assert out.get("auto_approve") is True


@pytest.mark.asyncio
async def test_classify_destructive_prod(admin: APIClient):
    out = await admin.post(
        "/api/security/classify",
        json_body={
            "capability": "execution:k8s.delete:prod",
            "args": {"command": "kubectl delete pod -n prod payments-abc"},
            "target_env": "prod",
            "raw_command": "kubectl delete pod -n prod payments-abc",
        },
    )
    assert out["level"] in {"destructive", "irreversible"}
    assert out["score"] >= 50
    assert out["requires_two_person"] is True


@pytest.mark.asyncio
async def test_public_key_endpoint_returns_hex(admin: APIClient):
    """Execution-service uses this to verify ExecutionTickets."""
    out = await admin.get("/api/security/public-key")
    assert "public_key_hex" in out
    assert len(out["public_key_hex"]) == 64  # 32-byte Ed25519 pub key in hex


@pytest.mark.asyncio
async def test_force_push_marked_at_least_destructive(admin: APIClient):
    out = await admin.post(
        "/api/security/classify",
        json_body={
            "capability": "execution:git.force-push",
            "args": {"command": "git push --force origin main"},
            "raw_command": "git push --force origin main",
        },
    )
    assert out["level"] in {"destructive", "irreversible"}
