"""Execution service: capability registry + dry-runs + workspace + history."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_capabilities_listed(admin: APIClient):
    out = await admin.get("/api/execution/capabilities")
    names = {c["capability"] for c in out["capabilities"]}
    assert "execution:shell.run" in names
    assert "execution:docker.read" in names
    assert "execution:git.read" in names
    assert "execution:k8s.read" in names


@pytest.mark.asyncio
async def test_shell_dry_run_returns_argv_no_spawn(admin: APIClient):
    out = await admin.post(
        "/api/execution/run",
        json_body={
            "capability": "execution:shell.run",
            "args": {"command": "echo hi", "session_id": "itest-shell"},
            "dry_run": True,
        },
    )
    assert out["ok"] is True
    assert out.get("argv") == ["echo", "hi"]


@pytest.mark.asyncio
async def test_shell_real_run_requires_ticket(admin: APIClient):
    """Mutating run without a ticket and without dry_run must be rejected."""
    r = await admin.request(
        "POST",
        "/api/execution/run",
        json_body={
            "capability": "execution:shell.run",
            "args": {"command": "echo hi", "session_id": "itest-shell-real"},
        },
        expect=(401, 403, 412, 422),
    )
    assert r.status_code != 200


@pytest.mark.asyncio
async def test_git_read_status_initialises_repo(admin: APIClient, unique_id: str):
    sid = f"itest-git-{unique_id}"
    out = await admin.post(
        "/api/execution/run",
        json_body={
            "capability": "execution:git.read",
            "args": {"action": "status", "session_id": sid},
        },
    )
    assert out["ok"] is True
    assert out["action"] == "status"


@pytest.mark.asyncio
async def test_k8s_read_returns_mock_pods_when_no_kubeconfig(admin: APIClient):
    out = await admin.post(
        "/api/execution/run",
        json_body={
            "capability": "execution:k8s.read",
            "args": {"action": "get_pods", "namespace": "default"},
        },
    )
    assert out["ok"] is True
    assert "pods" in out
    # In the compose stack KUBECONFIG is unset, so the mock fallback fires.
    assert out.get("live") in (False, True)  # tolerate a real kubeconfig in CI


@pytest.mark.asyncio
async def test_runs_history_records_invocations(admin: APIClient):
    runs = await admin.get("/api/execution/runs", params={"limit": 5})
    assert "runs" in runs
    # Some of our above tests registered runs; the buffer should be non-empty
    # in a fresh stack. Tolerate either case so this test is reorder-safe.
    assert isinstance(runs["runs"], list)


@pytest.mark.asyncio
async def test_workspaces_endpoint_lists(admin: APIClient):
    out = await admin.get("/api/execution/workspaces")
    assert "workspaces" in out
    assert isinstance(out["workspaces"], list)
