"""Docker connector — mock-mode tests + safety guards."""

from __future__ import annotations

import pytest

from app.connectors.docker import DockerConnector
from app.registry import ExecCtx


@pytest.fixture
def connector(monkeypatch):
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    # Force the docker SDK to fail to connect by pointing at an impossible socket.
    # The connector swallows the connection error and falls back to mock.
    monkeypatch.setenv("DOCKER_HOST", "unix:///nonexistent/docker.sock")
    return DockerConnector()


@pytest.fixture
def ctx():
    return ExecCtx(tenant_id="t", user_id="u", request_id="r")


def test_falls_back_to_mock_when_socket_unreachable(connector):
    assert connector.live is False


def test_actions_include_no_destructive_verbs(connector):
    names = {a.name for a in connector.actions()}
    # We deliberately do NOT expose remove/prune/run/create here.
    forbidden = {"remove_container", "prune", "run_container", "create_container", "remove_image"}
    assert forbidden.isdisjoint(names), f"connector exposed forbidden verbs: {names & forbidden}"


@pytest.mark.asyncio
async def test_list_containers_mock(connector, ctx):
    res = await connector.execute("list_containers", {}, ctx)
    assert res["mock"] is True
    assert isinstance(res["containers"], list) and res["containers"]


@pytest.mark.asyncio
async def test_list_containers_all_includes_exited(connector, ctx):
    res = await connector.execute("list_containers", {"all": True}, ctx)
    statuses = {c["status"] for c in res["containers"]}
    assert "exited" in statuses


@pytest.mark.asyncio
async def test_unknown_action_is_blocked_not_passed_through(connector, ctx):
    res = await connector.execute("rm_minus_rf_root", {}, ctx)
    assert res.get("blocked") is True


@pytest.mark.asyncio
async def test_inspect_requires_id(connector, ctx):
    with pytest.raises(ValueError):
        await connector.execute("inspect_container", {}, ctx)


@pytest.mark.asyncio
async def test_logs_tail_is_clamped(connector, ctx):
    res = await connector.execute("container_logs", {"id": "abc", "tail": 999_999}, ctx)
    assert res["tail"] <= 5000


@pytest.mark.asyncio
async def test_restart_timeout_is_clamped(connector, ctx):
    res = await connector.execute("restart_container", {"id": "abc", "timeout": 99_999}, ctx)
    assert res["timeout"] <= 120
    assert res["ok"] is True
