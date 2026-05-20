"""Mock-mode tests for the Jira and Slack additions."""

from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import pytest

from app.connectors.jira import JiraConnector, _jira_cloud_flag, _resolve_create_issue_project
from app.connectors.slack import SlackConnector
from app.registry import ExecCtx


@pytest.fixture
def ctx():
    return ExecCtx(tenant_id="t", user_id="u", request_id="r")


@pytest.fixture
def jira(monkeypatch):
    for env in ("JIRA_URL", "JIRA_USER", "JIRA_TOKEN", "JIRA_CLOUD"):
        monkeypatch.delenv(env, raising=False)
    return JiraConnector()


@pytest.fixture
def slack(monkeypatch):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    return SlackConnector()


def test_jira_cloud_flag_respects_explicit_server(monkeypatch):
    monkeypatch.setenv("JIRA_CLOUD", "0")
    assert _jira_cloud_flag("https://anything.example/jira") is False


def test_jira_cloud_flag_defaults_from_atlassian_net(monkeypatch):
    monkeypatch.delenv("JIRA_CLOUD", raising=False)
    assert _jira_cloud_flag("https://acme.atlassian.net") is True
    assert _jira_cloud_flag("https://jira.acme.corp") is False


@pytest.mark.asyncio
async def test_jira_client_uses_cloud_false_on_prem_url(monkeypatch):
    monkeypatch.setenv("JIRA_URL", "https://jira.internal.example")
    monkeypatch.setenv("JIRA_USER", "svc")
    monkeypatch.setenv("JIRA_TOKEN", "tok")
    monkeypatch.delenv("JIRA_CLOUD", raising=False)
    captured: dict[str, object] = {}

    def fake_jira(**kwargs: object) -> MagicMock:
        captured.update(kwargs)
        return MagicMock()

    atlassian_stub = types.ModuleType("atlassian")
    atlassian_stub.Jira = fake_jira  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "atlassian", atlassian_stub)

    c = JiraConnector()
    assert c.live is True
    assert c._jira() is not None
    assert captured.get("cloud") is False


def test_resolve_create_issue_project_uses_default_for_space_display_name(monkeypatch):
    monkeypatch.setenv("JIRA_DEFAULT_PROJECT", "SCRUM")
    key, err = _resolve_create_issue_project({"project": "HumynX"})
    assert err is None
    assert key == "SCRUM"


def test_resolve_create_issue_project_errors_when_display_name_no_default(monkeypatch):
    monkeypatch.delenv("JIRA_DEFAULT_PROJECT", raising=False)
    key, err = _resolve_create_issue_project({"project": "HumynX"})
    assert key is None
    assert err and "key" in err.lower()


def test_resolve_create_issue_project_accepts_scrum_key():
    key, err = _resolve_create_issue_project({"project": "SCRUM"})
    assert err is None
    assert key == "SCRUM"


@pytest.mark.asyncio
async def test_jira_create_issue_not_live_returns_ok_false(jira, ctx):
    res = await jira.execute(
        "create_issue",
        {"project": "SCRUM", "summary": "test issue", "issuetype": "Task"},
        ctx,
    )
    assert res.get("ok") is False
    assert res.get("mock") is True
    assert "error" in res


@pytest.mark.asyncio
async def test_jira_list_transitions_mock(jira, ctx):
    res = await jira.execute("list_transitions", {"key": "PROJ-123"}, ctx)
    assert res["mock"] is True
    names = {t["name"] for t in res["transitions"]}
    assert {"To Do", "In Progress", "Done"}.issubset(names)


@pytest.mark.asyncio
async def test_jira_transition_mock_returns_target(jira, ctx):
    res = await jira.execute("transition", {"key": "PROJ-123", "to": "In Review"}, ctx)
    assert res["ok"] is False
    assert res["to"] == "In Review"
    assert "error" in res


@pytest.mark.asyncio
async def test_slack_update_message_requires_ts(slack, ctx):
    res = await slack.execute("update_message", {"channel": "#hap-demo", "text": "x"}, ctx)
    assert res.get("error") == "missing 'ts'"


@pytest.mark.asyncio
async def test_slack_update_message_mock(slack, ctx):
    res = await slack.execute(
        "update_message",
        {"channel": "#hap-demo", "ts": "1730000000.000100", "text": "(updated)"},
        ctx,
    )
    assert res["ok"] is True


@pytest.mark.asyncio
async def test_slack_add_reaction_requires_ts(slack, ctx):
    res = await slack.execute("add_reaction", {"channel": "#hap-demo", "name": "rocket"}, ctx)
    assert res.get("error") == "missing 'ts'"


@pytest.mark.asyncio
async def test_slack_add_reaction_mock(slack, ctx):
    res = await slack.execute(
        "add_reaction",
        {"channel": "#hap-demo", "ts": "1730000000.000100", "name": "rocket"},
        ctx,
    )
    assert res["ok"] is True
    assert res["name"] == "rocket"
