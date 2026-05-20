"""Sandbox is the last line of defense — every dangerous pattern must be denied
even if classifier and approval somehow allowed it."""

from __future__ import annotations

import pytest

from app.sandbox import Sandbox, ValidationError


@pytest.fixture
def sandbox(tmp_path):
    return Sandbox(base_dir=str(tmp_path), timeout_seconds=5)


@pytest.mark.asyncio
async def test_simple_command_runs(sandbox):
    res = await sandbox.run(command='python -c "print(1+1)"', session_id="t")
    assert res.exit_code == 0
    assert res.stdout.strip() == "2"


@pytest.mark.asyncio
async def test_rm_rf_root_denied(sandbox):
    with pytest.raises(ValidationError):
        await sandbox.run(command="rm -rf /", session_id="t")


@pytest.mark.asyncio
async def test_shutdown_denied(sandbox):
    with pytest.raises(ValidationError):
        await sandbox.run(command="shutdown -h now", session_id="t")


@pytest.mark.asyncio
async def test_timeout(sandbox):
    res = await sandbox.run(command='python -c "import time; time.sleep(60)"', session_id="t")
    assert res.exit_code == 124
