"""Channel router — defaults + env overrides + glob patterns."""

from __future__ import annotations

import json

import pytest

from app.routing import Router


AVAILABLE = {"ws", "slack", "teams", "email"}


def test_defaults_route_approval_requested_to_ws_and_slack(monkeypatch):
    monkeypatch.delenv("HAP_NOTIFY_ROUTES", raising=False)
    monkeypatch.delenv("HAP_NOTIFY_FALLBACK", raising=False)
    r = Router()
    assert r.route(event="approval.requested", severity="warning", available=AVAILABLE) == ["ws", "slack"]


def test_defaults_route_critical_alert_to_all_four(monkeypatch):
    monkeypatch.delenv("HAP_NOTIFY_ROUTES", raising=False)
    r = Router()
    assert r.route(event="alert.disk_full", severity="critical", available=AVAILABLE) == ["ws", "slack", "teams", "email"]


def test_unmatched_event_uses_fallback(monkeypatch):
    monkeypatch.delenv("HAP_NOTIFY_ROUTES", raising=False)
    monkeypatch.setenv("HAP_NOTIFY_FALLBACK", "ws,email")
    r = Router()
    out = r.route(event="something.else", severity="info", available=AVAILABLE)
    # task.failed default rule is the closest match here; unmatched falls back to env.
    assert out == ["ws", "email"]


def test_router_drops_channels_not_available(monkeypatch):
    monkeypatch.delenv("HAP_NOTIFY_ROUTES", raising=False)
    r = Router()
    out = r.route(event="alert.x", severity="critical", available={"ws", "email"})
    assert out == ["ws", "email"]


def test_env_override_wins_over_defaults(monkeypatch):
    monkeypatch.setenv(
        "HAP_NOTIFY_ROUTES",
        json.dumps({"approval.requested:warning": ["email", "slack"]}),
    )
    r = Router()
    out = r.route(event="approval.requested", severity="warning", available=AVAILABLE)
    assert out == ["email", "slack"]


def test_glob_pattern_matches_severity(monkeypatch):
    monkeypatch.setenv(
        "HAP_NOTIFY_ROUTES",
        json.dumps({"alert.*:critical": ["email"]}),
    )
    r = Router()
    out = r.route(event="alert.disk_full", severity="critical", available=AVAILABLE)
    assert out == ["email"]


def test_malformed_env_falls_back_silently(monkeypatch):
    monkeypatch.setenv("HAP_NOTIFY_ROUTES", "not-json")
    r = Router()
    out = r.route(event="approval.requested", severity="warning", available=AVAILABLE)
    # Should still fall back to defaults instead of raising.
    assert out == ["ws", "slack"]
