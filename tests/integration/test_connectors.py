"""Tool connectors: list + execute mock paths."""

from __future__ import annotations

import pytest

from tests.integration.conftest import APIClient


@pytest.mark.asyncio
async def test_connectors_listed(admin: APIClient):
    out = await admin.get("/api/connectors/connectors")
    names = {c["name"] for c in out["connectors"]}
    for required in ("github", "jira", "slack", "kubectl", "jenkins", "docker"):
        assert required in names, f"missing connector {required!r}"
    gh = next(c for c in out["connectors"] if c["name"] == "github")
    assert "setup" in gh
    assert gh["setup"]["configured"] is gh["live"]


@pytest.mark.asyncio
async def test_github_list_prs_mock(admin: APIClient):
    out = await admin.post(
        "/api/connectors/connectors/github/execute",
        json_body={"action": "list_prs", "args": {"repo": "octocat/Hello-World"}},
    )
    assert isinstance(out.get("prs"), list)


@pytest.mark.asyncio
async def test_jira_search_mock(admin: APIClient):
    out = await admin.post(
        "/api/connectors/connectors/jira/execute",
        json_body={"action": "search", "args": {"jql": "project = PROJ"}},
    )
    assert isinstance(out.get("issues"), list)


@pytest.mark.asyncio
async def test_unknown_connector_404(admin: APIClient):
    r = await admin.request(
        "POST",
        "/api/connectors/connectors/no-such-connector/execute",
        json_body={"action": "ping", "args": {}},
        expect=(404, 422),
    )
    assert r.status_code in (404, 422)


@pytest.mark.asyncio
async def test_actions_endpoint_lists(admin: APIClient):
    out = await admin.get("/api/connectors/connectors/github/actions")
    assert any(a["name"] == "list_prs" for a in out["actions"])
    # Risk hint should be set on each action.
    assert all("risk_hint" in a for a in out["actions"])
    assert "setup" in out
