"""Channel adapters — mock-mode tests, no network, no creds."""

from __future__ import annotations

import asyncio

import pytest

from app.channels.base import NotificationEnvelope
from app.channels.email import EmailChannel
from app.channels.slack import SlackChannel
from app.channels.teams import TeamsChannel
from app.channels.ws import WSChannel


def _envelope(**overrides) -> NotificationEnvelope:
    base = dict(
        target="#hap-demo",
        subject="Test subject",
        body_text="Test body",
        severity="warning",
        event="alert.test",
        context={"task_id": "t-1"},
        request_id="r-1",
        tenant_id="default",
    )
    base.update(overrides)
    return NotificationEnvelope(**base)


# ── Slack ────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_slack_mock_returns_ok_with_preview(monkeypatch):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    ch = SlackChannel()
    assert ch.live is False
    res = await ch.send(_envelope())
    assert res.ok is True
    assert res.channel == "slack"
    assert res.extra.get("mock") is True
    assert "Test subject" in res.extra["preview"]


# ── Teams ────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_teams_mock_when_no_webhook(monkeypatch):
    monkeypatch.delenv("TEAMS_WEBHOOK_URL", raising=False)
    ch = TeamsChannel()
    try:
        assert ch.live is False
        res = await ch.send(_envelope(target="not-a-url"))
        assert res.ok is True
        card = res.extra["card"]
        assert card["@type"] == "MessageCard"
        assert card["title"] == "Test subject"
    finally:
        await ch.aclose()


@pytest.mark.asyncio
async def test_teams_marks_5xx_transient(monkeypatch):
    monkeypatch.setenv("TEAMS_WEBHOOK_URL", "https://example.invalid/hook")
    ch = TeamsChannel()
    try:
        # Stub the http client to return a 503.
        class _R:
            status_code = 503
            text = "service unavailable"

        async def fake_post(url, json=None):
            return _R()

        ch._http.post = fake_post  # type: ignore[assignment]
        res = await ch.send(_envelope(target="https://example.invalid/hook"))
        assert res.ok is False
        assert res.transient is True
        assert "503" in res.detail
    finally:
        await ch.aclose()


# ── Email ────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_email_rejects_invalid_address(monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    ch = EmailChannel()
    res = await ch.send(_envelope(target="not-an-email"))
    assert res.ok is False
    assert res.detail == "invalid email address"
    assert res.transient is False


@pytest.mark.asyncio
async def test_email_mock_when_no_smtp(monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    ch = EmailChannel()
    assert ch.live is False
    res = await ch.send(_envelope(target="ops@example.com"))
    assert res.ok is True
    assert res.extra["mock"] is True
    assert res.extra["subject"] == "Test subject"


# ── WS ───────────────────────────────────────────────────────────────────
class _FakeBus:
    def __init__(self):
        self.published: list[tuple[str, dict]] = []

    async def publish(self, channel: str, payload: dict) -> None:
        self.published.append((channel, payload))


@pytest.mark.asyncio
async def test_ws_publishes_to_user_channel():
    bus = _FakeBus()
    ch = WSChannel(bus=bus)
    assert ch.live is True
    res = await ch.send(_envelope(target="default:user-1", subject="Hello"))
    assert res.ok is True
    assert len(bus.published) == 1
    chan, payload = bus.published[0]
    assert "default" in chan and "user-1" in chan
    assert payload["type"] == "notification"
    assert payload["subject"] == "Hello"


@pytest.mark.asyncio
async def test_ws_rejects_malformed_target():
    bus = _FakeBus()
    ch = WSChannel(bus=bus)
    res = await ch.send(_envelope(target="missing-colon"))
    assert res.ok is False
    assert "tenant_id:user_id" in res.detail
