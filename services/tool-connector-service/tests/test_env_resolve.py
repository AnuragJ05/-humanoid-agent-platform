"""Credential overlay merge logic."""

from __future__ import annotations

import json

import pytest

from app.env_resolve import getenv_for_connector, reset_for_tests, set_connector_values


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setenv("HAP_CONNECTOR_SECRETS_PATH", str(tmp_path / "sec.json"))
    reset_for_tests()


def test_overlay_overrides_os_env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "env-token")
    set_connector_values("github", {"GITHUB_TOKEN": "ui-token"})
    assert getenv_for_connector("github", "GITHUB_TOKEN") == "ui-token"


def test_empty_overlay_falls_back(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "env-token")
    assert getenv_for_connector("github", "GITHUB_TOKEN") == "env-token"


def test_persistence_reload(tmp_path, monkeypatch):
    p = tmp_path / "sec.json"
    monkeypatch.setenv("HAP_CONNECTOR_SECRETS_PATH", str(p))
    reset_for_tests()
    set_connector_values("slack", {"SLACK_BOT_TOKEN": "xoxb-test"})
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw["slack"]["SLACK_BOT_TOKEN"] == "xoxb-test"
