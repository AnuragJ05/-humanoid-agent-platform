"""Notification service: templated event delivery + recent log."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_channels_listed(admin: APIClient):
    out = await admin.get("/api/notify/channels")
    names = {c["name"] for c in out["channels"]}
    for n in ("slack", "teams", "email", "ws"):
        assert n in names


@pytest.mark.asyncio
async def test_events_listed(admin: APIClient):
    out = await admin.get("/api/notify/events")
    assert "alert.critical" in out["events"]
    assert "approval.requested" in out["events"]


@pytest.mark.asyncio
async def test_send_event_records_delivery(admin: APIClient, unique_id: str):
    subject = f"itest alert {unique_id}"
    res = await admin.post(
        "/api/notify/notify/event",
        json_body={
            "event": "alert.critical",
            "severity": "critical",
            "context": {
                "subject": subject,
                "message": "this is an integration test",
                "source": "itest",
            },
        },
    )
    assert res["status"] in ("ok", "partial")
    assert len(res["deliveries"]) >= 1

    deliveries = await admin.get("/api/notify/deliveries", params={"limit": 50})
    rows = deliveries["deliveries"]
    assert any(r["subject"] == subject for r in rows)


@pytest.mark.asyncio
async def test_legacy_notify_endpoint_works(admin: APIClient, unique_id: str):
    res = await admin.post(
        "/api/notify/notify",
        json_body={
            "channel": "ws",
            "target": f"default:itest-{unique_id}",
            "title": f"itest {unique_id}",
            "body": "hello",
            "severity": "info",
            "event": "alert.test",
        },
    )
    assert res["status"] in ("ok", "failed")
    assert "delivery" in res
