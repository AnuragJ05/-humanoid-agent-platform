"""execution:docker.read — registration + smoke (live docker optional)."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_docker_read_dry_run(admin: APIClient):
    out = await admin.post(
        "/api/execution/run",
        json_body={
            "capability": "execution:docker.read",
            "args": {"action": "summary", "session_id": "it-docker-dry"},
            "dry_run": True,
        },
    )
    assert out["ok"] is True


@pytest.mark.asyncio
async def test_docker_read_summary_shape(admin: APIClient):
    out = await admin.post(
        "/api/execution/run",
        json_body={
            "capability": "execution:docker.read",
            "args": {"action": "summary", "session_id": "it-docker-sum"},
        },
    )
    assert "running_container_count" in out
    assert "ps_stdout" in out
