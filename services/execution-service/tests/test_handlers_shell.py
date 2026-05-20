"""Shell handler dry-run + happy path."""

from __future__ import annotations

import pytest

from app.handlers.base import HandlerContext
from app.handlers.shell import ShellRunHandler
from app.sandbox import Sandbox


def _ctx(tmp_path, *, dry_run: bool = False) -> HandlerContext:
    sandbox = Sandbox(base_dir=str(tmp_path), timeout_seconds=10)
    return HandlerContext(
        sandbox=sandbox,
        session_id="t",
        user_id="u",
        tenant_id="default",
        request_id="r",
        dry_run=dry_run,
    )


@pytest.mark.asyncio
async def test_dry_run_returns_argv(tmp_path):
    h = ShellRunHandler()
    res = await h.run({"command": "echo hello"}, _ctx(tmp_path, dry_run=True))
    assert res.ok is True
    assert res.detail == "dry-run"
    assert res.data["argv"] == ["echo", "hello"]


@pytest.mark.asyncio
async def test_dry_run_invalid_shlex_returns_error(tmp_path):
    h = ShellRunHandler()
    res = await h.run({"command": 'echo "unterminated'}, _ctx(tmp_path, dry_run=True))
    assert res.ok is False
    assert "shlex" in res.detail


@pytest.mark.asyncio
async def test_real_python_command_runs(tmp_path):
    h = ShellRunHandler()
    res = await h.run({"command": 'python -c "print(2+2)"'}, _ctx(tmp_path))
    assert res.ok is True
    assert res.data["exit_code"] == 0
    assert "4" in res.data["stdout"]


@pytest.mark.asyncio
async def test_empty_command_fails(tmp_path):
    h = ShellRunHandler()
    res = await h.run({"command": "   "}, _ctx(tmp_path))
    assert res.ok is False
    assert res.detail == "empty command"
