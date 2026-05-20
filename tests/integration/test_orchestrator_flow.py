"""End-to-end orchestrator drive: scenarios + WS event tape.

The full classify → approve → execute path is exercised in test_incident.py and
test_security_classifier.py — this one focuses on the realtime channel.
"""

from __future__ import annotations

import pytest

from tests.integration.conftest import (
    ADMIN_TOKEN,
    APIClient,
    realtime_events,
)


@pytest.mark.asyncio
async def test_create_session_returns_uuid(admin: APIClient):
    sess = await admin.post("/api/agent/sessions")
    assert "session_id" in sess
    assert sess["user_id"]


@pytest.mark.asyncio
async def test_list_scenarios(admin: APIClient):
    out = await admin.get("/api/agent/scenarios")
    assert isinstance(out["scenarios"], list)
    assert len(out["scenarios"]) >= 1


@pytest.mark.asyncio
@pytest.mark.slow
async def test_scenario_run_emits_realtime_events(admin: APIClient):
    """Run a scenario and watch task.created → plan.ready arrive over WS."""
    scenarios = await admin.get("/api/agent/scenarios")
    sc = scenarios["scenarios"][0]

    async with realtime_events(token=ADMIN_TOKEN) as tape:
        started = await admin.post(f"/api/agent/scenarios/{sc['id']}/run")
        assert started["status"] == "started"
        # Wait for the first plan.ready event for this session.
        evt = await tape.wait_for(
            lambda e: e.get("type") == "plan.ready"
                      and e.get("session_id") in (None, started["session_id"])
                      and isinstance(e.get("steps"), list),
            timeout=45.0,
        )
        assert evt["title"]
        assert len(evt["steps"]) >= 1


@pytest.mark.asyncio
async def test_admin_overview_reports_counts(admin: APIClient):
    overview = await admin.get("/api/agent/admin/overview")
    for key in ("sessions_total", "tasks_active", "approvals_pending"):
        assert key in overview
