"""Orchestrator's active-task tracker semantics.

We exercise the cancel helpers directly without spinning up Postgres or the
full orchestrator pipeline — the tracker is a pure dict + asyncio plumbing.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.application.orchestrator import Orchestrator


class _SMStub:
    """Async-sessionmaker stand-in that's never actually called by the tracker."""

    def __call__(self, *_a, **_kw):
        raise AssertionError("tracker tests should not touch the DB")


class _BusStub:
    async def publish(self, *_a, **_kw):
        return None

    async def aclose(self):
        return None


@pytest.fixture
def orch(monkeypatch):
    # Build a minimal orchestrator without invoking the LLM router init that
    # tries to talk to Redis. Easiest path: bypass __init__ and assign just
    # the fields the tracker uses.
    o = Orchestrator.__new__(Orchestrator)
    o._sm = _SMStub()
    o._bus = _BusStub()
    o._http = None
    o._identity = None
    o._router = None
    o._planner = None
    o._running = {}
    return o


async def _sleep_forever():
    while True:
        await asyncio.sleep(60)


@pytest.mark.asyncio
async def test_track_and_count(orch):
    fut = asyncio.create_task(_sleep_forever())
    orch.track_task(task_id="t-1", session_id="s-1", user_id="u-1", tenant_id="t", future=fut)
    try:
        assert orch.running_count() == 1
        listed = orch.list_running()
        assert listed[0]["task_id"] == "t-1"
        assert "future" not in listed[0]  # never serialise the asyncio.Task
    finally:
        fut.cancel()
        with pytest.raises(asyncio.CancelledError):
            await fut


@pytest.mark.asyncio
async def test_done_task_auto_removed(orch):
    async def quick():
        return "done"

    fut = asyncio.create_task(quick())
    orch.track_task(task_id="t-x", session_id="s", user_id="u", tenant_id="t", future=fut)
    await fut  # let it complete
    # done_callback runs after await.
    await asyncio.sleep(0)
    assert orch.running_count() == 0


@pytest.mark.asyncio
async def test_cancel_task_returns_true_and_cancels(orch):
    fut = asyncio.create_task(_sleep_forever())
    orch.track_task(task_id="t-1", session_id="s", user_id="u", tenant_id="t", future=fut)
    assert orch.cancel_task("t-1") is True
    with pytest.raises(asyncio.CancelledError):
        await fut


@pytest.mark.asyncio
async def test_cancel_unknown_task_returns_false(orch):
    assert orch.cancel_task("nope") is False


@pytest.mark.asyncio
async def test_cancel_session_only_targets_matching_session(orch):
    futs = [asyncio.create_task(_sleep_forever()) for _ in range(3)]
    orch.track_task(task_id="t1", session_id="A", user_id="u", tenant_id="t", future=futs[0])
    orch.track_task(task_id="t2", session_id="A", user_id="u", tenant_id="t", future=futs[1])
    orch.track_task(task_id="t3", session_id="B", user_id="u", tenant_id="t", future=futs[2])
    n = orch.cancel_session("A")
    assert n == 2
    # Drain to clean up.
    for i, f in enumerate(futs):
        if i < 2:
            with pytest.raises(asyncio.CancelledError):
                await f
        else:
            f.cancel()
            with pytest.raises(asyncio.CancelledError):
                await f


@pytest.mark.asyncio
async def test_cancel_user_only_targets_matching_user(orch):
    futs = [asyncio.create_task(_sleep_forever()) for _ in range(3)]
    orch.track_task(task_id="t1", session_id="s", user_id="alice", tenant_id="t", future=futs[0])
    orch.track_task(task_id="t2", session_id="s", user_id="alice", tenant_id="t", future=futs[1])
    orch.track_task(task_id="t3", session_id="s", user_id="bob",   tenant_id="t", future=futs[2])
    n = orch.cancel_user("alice")
    assert n == 2
    for i, f in enumerate(futs):
        if i < 2:
            with pytest.raises(asyncio.CancelledError):
                await f
        else:
            f.cancel()
            with pytest.raises(asyncio.CancelledError):
                await f


@pytest.mark.asyncio
async def test_cancel_all_cancels_every_in_flight(orch):
    futs = [asyncio.create_task(_sleep_forever()) for _ in range(4)]
    for i, f in enumerate(futs):
        orch.track_task(task_id=f"t{i}", session_id="s", user_id="u", tenant_id="t", future=f)
    n = orch.cancel_all()
    assert n == 4
    for f in futs:
        with pytest.raises(asyncio.CancelledError):
            await f


@pytest.mark.asyncio
async def test_already_done_tasks_skipped_in_cancel_counts(orch):
    async def quick():
        return None

    f_done = asyncio.create_task(quick())
    await f_done
    orch.track_task(task_id="done", session_id="s", user_id="u", tenant_id="t", future=f_done)
    f_live = asyncio.create_task(_sleep_forever())
    orch.track_task(task_id="live", session_id="s", user_id="u", tenant_id="t", future=f_live)
    # Done callback should have removed "done" already; cancel_all returns just 1.
    await asyncio.sleep(0)
    n = orch.cancel_all()
    assert n == 1
    with pytest.raises(asyncio.CancelledError):
        await f_live
