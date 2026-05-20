"""Isolate connector secret overlay between tests."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_connector_overlay(tmp_path, monkeypatch):
    monkeypatch.setenv("HAP_CONNECTOR_SECRETS_PATH", str(tmp_path / "connector_secrets.json"))
    from app.env_resolve import reset_for_tests

    reset_for_tests()
