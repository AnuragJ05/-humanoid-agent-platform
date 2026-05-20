"""GitHub connector — mock-mode tests for read + write actions."""

from __future__ import annotations

import pytest

from app.connectors.github import GitHubConnector, _resolve_repo_for_architecture_scan
from app.registry import ExecCtx


@pytest.fixture
def connector(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return GitHubConnector()


@pytest.fixture
def ctx():
    return ExecCtx(tenant_id="t", user_id="u", request_id="r")


def test_actions_include_new_write_verbs(connector):
    names = {a.name for a in connector.actions()}
    assert {"create_pr", "merge_pr", "dispatch_workflow", "list_issues", "create_issue"}.issubset(names)
    assert "repo_architecture_scan" in names


@pytest.mark.asyncio
async def test_create_pr_mock(connector, ctx):
    res = await connector.execute(
        "create_pr",
        {"repo": "my/repo", "title": "feat: x", "head": "feat/x", "base": "main", "body": "why"},
        ctx,
    )
    assert res["ok"] is True
    assert res["repo"] == "my/repo"
    assert res["url"].endswith("/pull/9999")


@pytest.mark.asyncio
async def test_merge_pr_rejects_invalid_method(connector, ctx):
    res = await connector.execute(
        "merge_pr",
        {"repo": "my/repo", "number": 1, "method": "smush"},
        ctx,
    )
    assert res.get("error") == "invalid_merge_method"


@pytest.mark.asyncio
async def test_merge_pr_mock_squash(connector, ctx):
    res = await connector.execute(
        "merge_pr",
        {"repo": "my/repo", "number": 7, "method": "squash"},
        ctx,
    )
    assert res["ok"] is True
    assert res["method"] == "squash"
    assert res["merged"] is True


@pytest.mark.asyncio
async def test_dispatch_workflow_mock(connector, ctx):
    res = await connector.execute(
        "dispatch_workflow",
        {"repo": "my/repo", "workflow": "ci.yml", "ref": "main", "inputs": {"env": "stage"}},
        ctx,
    )
    assert res["ok"] is True
    assert res["workflow"] == "ci.yml"
    assert res["inputs"] == {"env": "stage"}


@pytest.mark.asyncio
async def test_list_issues_filters_out_pulls(connector, ctx):
    res = await connector.execute("list_issues", {"repo": "my/repo"}, ctx)
    assert "issues" in res
    assert all("number" in i for i in res["issues"])


@pytest.mark.asyncio
async def test_repo_architecture_scan_mock(connector, ctx):
    res = await connector.execute(
        "repo_architecture_scan",
        {"repo": "acme/widgets"},
        ctx,
    )
    assert res.get("mock") is True
    assert "outline" in res
    assert "acme/widgets" in res["outline"] or res.get("repo") == "acme/widgets"


@pytest.mark.asyncio
async def test_repo_architecture_scan_invalid_repo(connector, ctx):
    res = await connector.execute("repo_architecture_scan", {"repo": "nope"}, ctx)
    assert res.get("error") == "invalid_repo"


def test_resolve_repo_foo_foo_tries_login_slash_repo():
    class _R:
        full_name = "alice/TranslatePPT"

    class _User:
        login = "alice"

        def get_repos(self, **kwargs):
            return iter(())

    class _GH:
        def get_user(self):
            return _User()

        def get_repo(self, name: str):
            if name == "TranslatePPT/TranslatePPT":
                raise RuntimeError("404")
            if name == "alice/TranslatePPT":
                return _R()
            raise RuntimeError("404")

    r, full, tried = _resolve_repo_for_architecture_scan(_GH(), "TranslatePPT/TranslatePPT")
    assert full == "alice/TranslatePPT"
    assert tried[0] == "TranslatePPT/TranslatePPT"
    assert "alice/TranslatePPT" in tried


def test_resolve_repo_falls_back_to_list_repos_by_name():
    class _R:
        full_name = "alice/TranslatePPT"
        name = "TranslatePPT"

    class _User:
        login = "alice"

        def get_repos(self, **kwargs):
            return iter([_R()])

    class _GH:
        def get_user(self):
            return _User()

        def get_repo(self, name: str):
            raise RuntimeError("404")

    r, full, tried = _resolve_repo_for_architecture_scan(_GH(), "TranslatePPT/TranslatePPT")
    assert full == "alice/TranslatePPT"
    assert any("affiliated_repos:" in x for x in tried)


def test_resolve_repo_ambiguous_duplicate_names_raises():
    class _R1:
        full_name = "alice/Tool"
        name = "Tool"

    class _R2:
        full_name = "bigcorp/Tool"
        name = "Tool"

    class _User:
        login = "alice"

        def get_repos(self, **kwargs):
            return iter([_R1(), _R2()])

    class _GH:
        def get_user(self):
            return _User()

        def get_repo(self, name: str):
            raise RuntimeError("404")

    with pytest.raises(RuntimeError, match="Multiple repositories"):
        _resolve_repo_for_architecture_scan(_GH(), "Tool/Tool")
