"""Incident command: drain blocks, kill_all aggregates, resume restores."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_initial_state_running(admin: APIClient):
    state = await admin.get("/api/agent/admin/incident/state")
    assert state["state"] == "running"
    assert state["accepting_new_tasks"] is True


@pytest.mark.asyncio
@pytest.mark.slow
async def test_drain_blocks_new_tasks_then_resume_restores(admin: APIClient):
    # Make sure we're running (in case a previous test left things draining).
    await admin.post("/api/agent/admin/incident/resume", json_body={"reason": "itest setup"})

    # Drain.
    res = await admin.post(
        "/api/agent/admin/incident/drain",
        json_body={"reason": "itest drain"},
    )
    assert res["state"] == "draining"

    try:
        # New scenario POST must be 503 while draining.
        scenarios = await admin.get("/api/agent/scenarios")
        sc = scenarios["scenarios"][0]
        r = await admin.request(
            "POST",
            f"/api/agent/scenarios/{sc['id']}/run",
            expect=503,
        )
        assert r.status_code == 503
        body = r.json()
        assert body["error"] == "kill_switch_active"
    finally:
        # Always lift the switch so other tests can run.
        restored = await admin.post(
            "/api/agent/admin/incident/resume",
            json_body={"reason": "itest cleanup"},
        )
        assert restored["state"] == "running"


@pytest.mark.asyncio
@pytest.mark.slow
async def test_kill_all_returns_aggregated_results(admin: APIClient):
    """We don't actually need anything in flight — the aggregated result still
    includes downstream attempts."""
    try:
        out = await admin.post(
            "/api/agent/admin/kill_all",
            json_body={"reason": "itest kill_all", "downstream": True},
        )
        assert "aborted_tasks" in out
        assert "in_flight_cancelled" in out
        assert "downstream" in out
        # Downstream must have been called and structured.
        ds = out["downstream"]
        assert {"execution", "security_vault"}.issubset(ds.keys())
    finally:
        # Resume so other tests aren't blocked.
        await admin.post(
            "/api/agent/admin/incident/resume",
            json_body={"reason": "itest cleanup"},
        )


@pytest.mark.asyncio
async def test_state_endpoint_includes_running_list(admin: APIClient):
    state = await admin.get("/api/agent/admin/incident/state")
    assert "running" in state
    assert isinstance(state["running"], list)
