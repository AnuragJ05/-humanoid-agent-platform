"""IncidentController state transitions + tracker cancel semantics."""

from __future__ import annotations

import asyncio

import pytest

from app.incident import IncidentController


class _FakeOrch:
    """Mimics the bits of Orchestrator that IncidentController touches."""

    def __init__(self):
        self.cancelled_all = 0
        self.cancelled_tasks: list[str] = []
        self.cancelled_sessions: list[str] = []
        self.cancelled_users: list[str] = []
        self._running_count = 3

    def running_count(self) -> int:
        return self._running_count

    def list_running(self) -> list[dict]:
        return []

    def cancel_all(self) -> int:
        n = self._running_count
        self.cancelled_all += n
        self._running_count = 0
        return n

    def cancel_task(self, task_id: str) -> bool:
        self.cancelled_tasks.append(task_id)
        return True

    def cancel_session(self, sid: str) -> int:
        self.cancelled_sessions.append(sid)
        return 1

    def cancel_user(self, uid: str) -> int:
        self.cancelled_users.append(uid)
        return 2


class _AuditCollector:
    def __init__(self):
        self.events: list[tuple[str, str, dict]] = []

    async def __call__(self, action: str, target: str, payload: dict) -> None:
        self.events.append((action, target, payload))


@pytest.fixture
def setup():
    orch = _FakeOrch()
    audit = _AuditCollector()
    ctrl = IncidentController(orchestrator=orch, audit=audit, downstream=None)
    return ctrl, orch, audit


@pytest.mark.asyncio
async def test_initial_state_is_running(setup):
    ctrl, _, _ = setup
    assert ctrl.state == "running"
    assert ctrl.is_accepting_new_tasks() is True


@pytest.mark.asyncio
async def test_drain_blocks_new_tasks_but_doesnt_cancel(setup):
    ctrl, orch, audit = setup
    res = await ctrl.drain(actor="alice", reason="rate-limit incident")
    assert res["state"] == "draining"
    assert res["from"] == "running"
    assert ctrl.is_accepting_new_tasks() is False
    assert orch.cancelled_all == 0  # drain MUST NOT cancel in-flight
    assert audit.events[-1][0] == "incident.draining"


@pytest.mark.asyncio
async def test_resume_returns_to_running(setup):
    ctrl, _, _ = setup
    await ctrl.drain(actor="alice")
    res = await ctrl.resume(actor="alice", reason="all clear")
    assert res["state"] == "running"
    assert ctrl.is_accepting_new_tasks() is True


@pytest.mark.asyncio
async def test_kill_all_cancels_then_blocks(setup):
    ctrl, orch, audit = setup
    res = await ctrl.kill_all(actor="alice", reason="prod fire", downstream=False)
    assert res["state"] == "killed"
    assert res["in_flight_cancelled"] == 3
    assert orch.cancelled_all == 3
    assert ctrl.is_accepting_new_tasks() is False
    actions = [e[0] for e in audit.events]
    assert "incident.killed" in actions


@pytest.mark.asyncio
async def test_kill_all_can_resume(setup):
    ctrl, _, _ = setup
    await ctrl.kill_all(actor="alice", downstream=False)
    res = await ctrl.resume(actor="bob", reason="cleared")
    assert res["state"] == "running"


@pytest.mark.asyncio
async def test_granular_kill_task(setup):
    ctrl, orch, audit = setup
    res = await ctrl.kill_task("t-1", actor="alice")
    assert res == {"ok": True, "task_id": "t-1"}
    assert orch.cancelled_tasks == ["t-1"]
    assert audit.events[-1][0] == "incident.kill_task"


@pytest.mark.asyncio
async def test_granular_kill_session(setup):
    ctrl, orch, _ = setup
    res = await ctrl.kill_session("s-1", actor="alice")
    assert res == {"cancelled": 1, "session_id": "s-1"}
    assert orch.cancelled_sessions == ["s-1"]


@pytest.mark.asyncio
async def test_granular_kill_user(setup):
    ctrl, orch, _ = setup
    res = await ctrl.kill_user("u-1", actor="alice")
    assert res == {"cancelled": 2, "user_id": "u-1"}
    assert orch.cancelled_users == ["u-1"]


@pytest.mark.asyncio
async def test_snapshot_includes_in_flight_count(setup):
    ctrl, orch, _ = setup
    snap = ctrl.snapshot()
    assert snap["in_flight"] == 3
    assert snap["state"] == "running"
    assert snap["accepting_new_tasks"] is True


@pytest.mark.asyncio
async def test_audit_records_state_change_with_reason(setup):
    ctrl, _, audit = setup
    await ctrl.drain(actor="alice", reason="maintenance window")
    last = audit.events[-1]
    assert last[0] == "incident.draining"
    assert last[2]["reason"] == "maintenance window"
    assert last[2]["from"] == "running"
    assert last[2]["to"] == "draining"
