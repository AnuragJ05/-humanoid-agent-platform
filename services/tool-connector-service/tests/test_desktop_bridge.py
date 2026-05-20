"""Desktop bridge connector — mock path when bridge URL/token unset."""

from __future__ import annotations

from typing import Any

import pytest

from app.connectors.desktop_bridge import DesktopBridgeConnector
from app.registry import ExecCtx


@pytest.fixture
def connector(monkeypatch):
    monkeypatch.delenv("DESKTOP_BRIDGE_URL", raising=False)
    monkeypatch.delenv("DESKTOP_BRIDGE_TOKEN", raising=False)
    monkeypatch.setattr(
        "app.connectors.desktop_bridge._running_in_docker_container",
        lambda: False,
    )
    return DesktopBridgeConnector()


@pytest.fixture
def ctx():
    return ExecCtx(tenant_id="t", user_id="u", request_id="r")


@pytest.mark.asyncio
async def test_not_live_returns_mock_instructions(connector, ctx):
    res = await connector.execute("mkdir_under_profile", {"relative_path": "Desktop/x"}, ctx)
    assert res.get("live") is False
    assert res.get("mock") is True


@pytest.mark.asyncio
async def test_live_without_token_attempts_post(monkeypatch, ctx):
    """No DESKTOP_BRIDGE_TOKEN: connector still POSTs (unsigned); bridge must allow on loopback."""
    monkeypatch.setenv("DESKTOP_BRIDGE_URL", "http://127.0.0.1:9")
    c = DesktopBridgeConnector()
    assert c.live is True
    res = await c.execute("open_url", {"url": "https://example.com"}, ctx)
    assert res.get("mock") is not True
    assert res.get("ok") is False
    assert res.get("error") or res.get("status_code")


@pytest.mark.asyncio
async def test_bridge_status_without_url(connector, ctx):
    res = await connector.execute("bridge_status", {}, ctx)
    assert res.get("reachable") is False
    assert res.get("live") is False
    assert "DESKTOP_BRIDGE_URL" in str(res.get("reason", ""))


@pytest.mark.asyncio
async def test_bridge_status_reachable(monkeypatch, ctx):
    monkeypatch.setenv("DESKTOP_BRIDGE_URL", "http://127.0.0.1:18795")

    class _Resp:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"status": "ok", "pid": 1}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url: str):
            assert url.endswith("/healthz")
            return _Resp()

    monkeypatch.setattr("app.connectors.desktop_bridge.httpx.AsyncClient", lambda **kw: _Client())

    c = DesktopBridgeConnector()
    res = await c.execute("bridge_status", {}, ctx)
    assert res.get("ok") is True
    assert res.get("reachable") is True
    assert res.get("bridge", {}).get("status") == "ok"


def test_capabilities_declared():
    c = DesktopBridgeConnector()
    assert "connector:desktop.read" in c.capabilities
    assert "connector:desktop.write" in c.capabilities


@pytest.mark.asyncio
async def test_read_text_under_profile_posts_json(monkeypatch, ctx):
    monkeypatch.setenv("DESKTOP_BRIDGE_URL", "http://127.0.0.1:9")
    captured: dict[str, Any] = {}

    class _Resp:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"ok": True, "content": "hello", "truncated": False, "byte_length": 5}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url: str, json=None, headers=None):
            captured["json"] = json
            return _Resp()

    monkeypatch.setattr("app.connectors.desktop_bridge.httpx.AsyncClient", lambda **kw: _Client())
    c = DesktopBridgeConnector()
    res = await c.execute(
        "read_text_under_profile",
        {"relative_path": "Desktop/note.txt", "max_bytes": 1000},
        ctx,
    )
    assert res.get("ok") is True
    assert res.get("content") == "hello"
    assert captured["json"] == {
        "action": "read_text_under_profile",
        "relative_path": "Desktop/note.txt",
        "max_bytes": 1000,
    }


@pytest.mark.asyncio
async def test_write_text_under_profile_posts_json(monkeypatch, ctx):
    monkeypatch.setenv("DESKTOP_BRIDGE_URL", "http://127.0.0.1:9")
    captured: dict[str, Any] = {}

    class _Resp:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"ok": True, "path": "/x", "byte_length": 2}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url: str, json=None, headers=None):
            captured["json"] = json
            return _Resp()

    monkeypatch.setattr("app.connectors.desktop_bridge.httpx.AsyncClient", lambda **kw: _Client())
    c = DesktopBridgeConnector()
    res = await c.execute(
        "write_text_under_profile",
        {"relative_path": "Desktop/a.txt", "content": "hi"},
        ctx,
    )
    assert res.get("ok") is True
    assert captured["json"] == {
        "action": "write_text_under_profile",
        "relative_path": "Desktop/a.txt",
        "content": "hi",
    }


@pytest.mark.asyncio
async def test_run_allowed_command_posts_argv(monkeypatch, ctx):
    monkeypatch.setenv("DESKTOP_BRIDGE_URL", "http://127.0.0.1:9")
    captured: dict[str, Any] = {}

    class _Resp:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"ok": True, "returncode": 0, "stdout": "hi", "stderr": ""}

    class _Client:
        def __init__(self, **kw):
            captured["timeout"] = kw.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url: str, json=None, headers=None):
            captured["url"] = url
            captured["json"] = json
            return _Resp()

    monkeypatch.setattr("app.connectors.desktop_bridge.httpx.AsyncClient", lambda **kw: _Client(**kw))
    c = DesktopBridgeConnector()
    res = await c.execute("run_allowed_command", {"argv": ["echo", "hello"]}, ctx)
    assert res.get("ok") is True
    assert captured["json"] == {"action": "run_allowed_command", "argv": ["echo", "hello"]}
    assert captured["timeout"] >= 30.0


@pytest.mark.asyncio
async def test_run_allowed_command_requires_argv_list(monkeypatch, ctx):
    monkeypatch.setenv("DESKTOP_BRIDGE_URL", "http://127.0.0.1:9")
    c = DesktopBridgeConnector()
    res = await c.execute("run_allowed_command", {}, ctx)
    assert res.get("ok") is False
    assert res.get("error") == "argv_required_non_empty_list"


def test_default_base_inside_container_when_url_empty(monkeypatch):
    monkeypatch.delenv("DESKTOP_BRIDGE_URL", raising=False)
    monkeypatch.setattr(
        "app.connectors.desktop_bridge._running_in_docker_container",
        lambda: True,
    )
    c = DesktopBridgeConnector()
    assert c.live is True
    assert c._base == "http://host.docker.internal:18795"
