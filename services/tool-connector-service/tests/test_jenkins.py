"""Jenkins connector — mock-mode tests (no creds, no network)."""

from __future__ import annotations

import pytest

from app.connectors.jenkins import JenkinsConnector
from app.registry import ExecCtx


@pytest.fixture
def connector(monkeypatch):
    # Force mock mode by clearing any local creds.
    for env in ("JENKINS_URL", "JENKINS_USER", "JENKINS_TOKEN"):
        monkeypatch.delenv(env, raising=False)
    return JenkinsConnector()


@pytest.fixture
def ctx():
    return ExecCtx(tenant_id="t", user_id="u", request_id="r")


def test_connector_metadata(connector):
    assert connector.name == "jenkins"
    assert connector.live is False
    caps = set(connector.capabilities)
    assert {"connector:jenkins.read", "connector:jenkins.write"}.issubset(caps)


def test_actions_cover_required_verbs(connector):
    names = {a.name for a in connector.actions()}
    assert {"list_jobs", "get_job", "trigger_build", "get_build_status", "get_build_log"}.issubset(names)


@pytest.mark.asyncio
async def test_list_jobs_mock(connector, ctx):
    res = await connector.execute("list_jobs", {}, ctx)
    assert res["mock"] is True
    assert res["live"] is False
    assert isinstance(res["jobs"], list) and res["jobs"]


@pytest.mark.asyncio
async def test_trigger_build_mock(connector, ctx):
    res = await connector.execute("trigger_build", {"job": "payments-svc-build", "parameters": {"BRANCH": "main"}}, ctx)
    assert res["mock"] is True
    assert res["ok"] is True
    assert res["job"] == "payments-svc-build"
    assert res["parameters"] == {"BRANCH": "main"}


@pytest.mark.asyncio
async def test_get_build_status_mock(connector, ctx):
    res = await connector.execute("get_build_status", {"job": "payments-svc-build", "build_number": 412}, ctx)
    assert res["mock"] is True
    assert res["number"] == 412
    assert res["result"] in {"SUCCESS", "FAILURE", "UNSTABLE", "ABORTED"}


@pytest.mark.asyncio
async def test_get_build_log_clamps_tail(connector, ctx):
    res = await connector.execute(
        "get_build_log",
        {"job": "payments-svc-build", "build_number": 412, "tail_kb": 9999},
        ctx,
    )
    assert res["tail_kb"] <= 256, "tail_kb must be clamped to 256"


@pytest.mark.asyncio
async def test_missing_required_arg_raises(connector, ctx):
    with pytest.raises(ValueError):
        await connector.execute("get_job", {}, ctx)
