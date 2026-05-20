"""Delivery loop — retries on transient, gives up on permanent, logs every attempt."""

from __future__ import annotations

import asyncio
import itertools

import pytest

from app.channels.base import DeliveryResult, NotificationEnvelope
from app.delivery import DeliveryRecorder, deliver


def _envelope() -> NotificationEnvelope:
    return NotificationEnvelope(
        target="t",
        subject="s",
        body_text="b",
        severity="warning",
        event="alert.test",
    )


class _ScriptedChannel:
    name = "scripted"
    live = True

    def __init__(self, results):
        self._results = iter(results)
        self.calls = 0

    async def send(self, envelope):
        self.calls += 1
        return next(self._results)


@pytest.mark.asyncio
async def test_succeeds_on_first_try():
    ch = _ScriptedChannel([DeliveryResult(ok=True, channel="scripted", target="t", detail="ok")])
    res, attempts = await deliver(channel=ch, envelope=_envelope(), max_retries=3, base_backoff=0.0)
    assert res.ok is True
    assert attempts == 1
    assert ch.calls == 1


@pytest.mark.asyncio
async def test_retries_on_transient_then_succeeds():
    ch = _ScriptedChannel([
        DeliveryResult(ok=False, channel="scripted", target="t", detail="503", transient=True),
        DeliveryResult(ok=False, channel="scripted", target="t", detail="503", transient=True),
        DeliveryResult(ok=True,  channel="scripted", target="t", detail="ok"),
    ])
    res, attempts = await deliver(channel=ch, envelope=_envelope(), max_retries=3, base_backoff=0.0)
    assert res.ok is True
    assert attempts == 3


@pytest.mark.asyncio
async def test_gives_up_on_permanent_immediately():
    ch = _ScriptedChannel([
        DeliveryResult(ok=False, channel="scripted", target="t", detail="bad creds", transient=False),
    ])
    res, attempts = await deliver(channel=ch, envelope=_envelope(), max_retries=5, base_backoff=0.0)
    assert res.ok is False
    assert attempts == 1
    assert ch.calls == 1


@pytest.mark.asyncio
async def test_caps_at_max_retries_for_transient():
    ch = _ScriptedChannel(itertools.repeat(
        DeliveryResult(ok=False, channel="scripted", target="t", detail="timeout", transient=True),
    ))
    res, attempts = await deliver(channel=ch, envelope=_envelope(), max_retries=2, base_backoff=0.0)
    assert res.ok is False
    assert attempts == 3  # 1 initial + 2 retries


@pytest.mark.asyncio
async def test_exception_in_send_is_treated_as_transient():
    class _BoomChannel:
        name = "boom"
        live = True

        def __init__(self):
            self.calls = 0

        async def send(self, envelope):
            self.calls += 1
            raise RuntimeError("boom")

    ch = _BoomChannel()
    res, attempts = await deliver(channel=ch, envelope=_envelope(), max_retries=1, base_backoff=0.0)
    assert res.ok is False
    assert attempts == 2  # 1 initial + 1 retry
    assert "boom" in res.detail


def test_recorder_keeps_ring_buffer_bounded():
    rec = DeliveryRecorder(max_records=3, audit_client=None)
    env = _envelope()
    for i in range(5):
        rec.record(
            envelope=env,
            result=DeliveryResult(ok=True, channel="ws", target=f"t-{i}", detail="ok"),
            attempts=1,
            principal=None,
        )
    out = rec.list(limit=10)
    assert len(out) == 3
    # Newest first, so the latest target should be at the head.
    assert out[0]["target"] == "t-4"
    assert out[-1]["target"] == "t-2"
