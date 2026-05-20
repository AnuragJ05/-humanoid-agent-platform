"""Git handlers — exercises the real GitPython path inside a temp repo."""

from __future__ import annotations

import pytest

git = pytest.importorskip("git")  # noqa: F841

from app.handlers.base import HandlerContext
from app.handlers.git import GitReadHandler, GitWriteHandler


class _SandboxStub:
    def __init__(self, base):
        self._base = base

    def workspace_for(self, _sid):
        return self._base


def _ctx(tmp_path, *, dry_run: bool = False) -> HandlerContext:
    return HandlerContext(
        sandbox=_SandboxStub(tmp_path),
        session_id="t",
        user_id="u",
        tenant_id="default",
        request_id="r",
        dry_run=dry_run,
    )


@pytest.mark.asyncio
async def test_status_initialises_empty_repo(tmp_path):
    h = GitReadHandler()
    res = await h.run({"action": "status"}, _ctx(tmp_path))
    assert res.ok is True
    assert res.data["action"] == "status"
    assert "branch" in res.data


@pytest.mark.asyncio
async def test_unknown_read_action_fails(tmp_path):
    h = GitReadHandler()
    res = await h.run({"action": "blink"}, _ctx(tmp_path))
    assert res.ok is False
    assert "unknown" in res.detail


@pytest.mark.asyncio
async def test_write_rejects_protected_branch(tmp_path):
    h = GitWriteHandler()
    res = await h.run(
        {"action": "checkout_branch", "branch": "main"},
        _ctx(tmp_path),
    )
    assert res.ok is False
    assert "protected" in res.detail


@pytest.mark.asyncio
async def test_write_rejects_release_pattern(tmp_path):
    h = GitWriteHandler()
    res = await h.run(
        {"action": "checkout_branch", "branch": "release/2025-q4"},
        _ctx(tmp_path),
    )
    assert res.ok is False


@pytest.mark.asyncio
async def test_dry_run_checkout_does_not_create_branch(tmp_path):
    from git import Repo

    repo = Repo.init(str(tmp_path), initial_branch="main")
    # Need at least one commit so the head ref resolves.
    (tmp_path / "README.md").write_text("hi")
    repo.index.add(["README.md"])
    repo.git.config("user.email", "test@example.com")
    repo.git.config("user.name", "test")
    repo.index.commit("init")

    h = GitWriteHandler()
    res = await h.run(
        {"action": "checkout_branch", "branch": "feature/x"},
        _ctx(tmp_path, dry_run=True),
    )
    assert res.ok is True
    assert res.data["dry_run"] is True
    # No new branch created.
    assert "feature/x" not in [h.name for h in repo.heads]


@pytest.mark.asyncio
async def test_real_checkout_then_commit_then_push_dry_run(tmp_path):
    from git import Repo

    repo = Repo.init(str(tmp_path), initial_branch="main")
    repo.git.config("user.email", "test@example.com")
    repo.git.config("user.name", "test")
    (tmp_path / "README.md").write_text("hi")
    repo.index.add(["README.md"])
    repo.index.commit("init")

    h = GitWriteHandler()
    res = await h.run(
        {"action": "checkout_branch", "branch": "feature/x"},
        _ctx(tmp_path),
    )
    assert res.ok is True
    assert "feature/x" in [b.name for b in repo.heads]

    (tmp_path / "note.txt").write_text("change")
    res = await h.run(
        {"action": "commit", "branch": "feature/x", "add": ["note.txt"], "message": "add note"},
        _ctx(tmp_path),
    )
    assert res.ok is True
    assert "sha" in res.data or res.data.get("nothing_to_commit") is True

    res = await h.run(
        {"action": "push", "branch": "feature/x", "remote": "origin"},
        _ctx(tmp_path, dry_run=True),
    )
    assert res.ok is True
    assert res.data["dry_run"] is True
