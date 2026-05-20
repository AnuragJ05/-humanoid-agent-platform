"""New sandbox features: workspace listing/cleanup + output truncation."""

from __future__ import annotations

import pytest

from app.sandbox import Sandbox


@pytest.mark.asyncio
async def test_workspace_listing_and_cleanup(tmp_path, monkeypatch):
    s = Sandbox(base_dir=str(tmp_path), timeout_seconds=10)
    # Create two sessions.
    await s.run(command='python -c "open(\'a\',\'w\').write(\'x\')"', session_id="s1")
    await s.run(command='python -c "open(\'b\',\'w\').write(\'yy\')"', session_id="s2")

    rows = s.list_workspaces()
    sids = {r["session_id"] for r in rows}
    assert {"s1", "s2"}.issubset(sids)

    tree = s.workspace_tree("s1")
    assert any(t["path"] == "a" for t in tree)

    n = s.cleanup("s1")
    assert n == 1
    sids2 = {r["session_id"] for r in s.list_workspaces()}
    assert "s1" not in sids2
    assert "s2" in sids2


@pytest.mark.asyncio
async def test_output_truncation(monkeypatch, tmp_path):
    monkeypatch.setenv("HAP_EXEC_OUTPUT_MAX_BYTES", "1024")
    s = Sandbox(base_dir=str(tmp_path), timeout_seconds=10)
    # Generate ~10 KB of output.
    res = await s.run(
        command='python -c "print(\'x\'*5000); print(\'y\'*5000)"',
        session_id="t",
    )
    assert res.exit_code == 0
    assert res.truncated is True
    assert "[... truncated" in res.stdout


@pytest.mark.asyncio
async def test_cleanup_missing_workspace_returns_zero(tmp_path):
    s = Sandbox(base_dir=str(tmp_path), timeout_seconds=5)
    assert s.cleanup("nonexistent") == 0


@pytest.mark.asyncio
async def test_workspace_tree_for_missing_returns_empty(tmp_path):
    s = Sandbox(base_dir=str(tmp_path), timeout_seconds=5)
    assert s.workspace_tree("nope") == []


@pytest.mark.asyncio
async def test_run_stream_emits_stdout_then_exit(tmp_path):
    s = Sandbox(base_dir=str(tmp_path), timeout_seconds=10)
    items: list[dict] = []
    async for item in s.run_stream(
        command='python -c "print(\'one\'); print(\'two\')"',
        session_id="t",
    ):
        items.append(item)
    # Last item is the exit frame.
    assert items[-1]["type"] == "exit"
    assert items[-1]["exit_code"] == 0
    text = " ".join(i.get("line", "") for i in items if "line" in i)
    assert "one" in text and "two" in text
