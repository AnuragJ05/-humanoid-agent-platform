"""Audit hash chain: append, verify, tamper, detect."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_append_event_returns_hash(admin: APIClient, unique_id: str):
    out = await admin.post(
        "/api/audit/events",
        json_body={
            "actor_kind": "system",
            "action": "itest.append",
            "target": f"itest-{unique_id}",
            "payload": {"hello": "world"},
        },
    )
    assert "this_hash" in out and len(out["this_hash"]) == 64
    assert "prev_hash" in out


@pytest.mark.asyncio
async def test_verify_chain_passes_initially(admin: APIClient):
    out = await admin.get("/api/audit/verify")
    assert out["ok"] is True
    assert out["verified"] >= 1


@pytest.mark.asyncio
async def test_tamper_then_verify_detects(admin: APIClient, unique_id: str):
    # Seed an event so we have something to tamper.
    await admin.post(
        "/api/audit/events",
        json_body={
            "actor_kind": "system",
            "action": "itest.tamper",
            "target": f"itest-{unique_id}",
            "payload": {"k": 1},
        },
    )
    tampered = await admin.post("/api/audit/_demo_tamper")
    assert "tampered_id" in tampered
    out = await admin.get("/api/audit/verify")
    assert out["ok"] is False
    assert out["first_break"] is not None


@pytest.mark.asyncio
async def test_events_list_returns_recent(admin: APIClient):
    out = await admin.get("/api/audit/events", params={"limit": 5})
    assert "events" in out
    assert isinstance(out["events"], list)
