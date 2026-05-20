"""execution:shell.run handler — shells a single command in the sandbox.

`dry_run=True` returns the parsed argv + the resolved working directory
without spawning a child. Useful for previewing a multi-step plan in the UI.
"""

from __future__ import annotations

import shlex
import time
from typing import Any

from app.handlers.base import HandlerContext, HandlerResult


class ShellRunHandler:
    capability = "execution:shell.run"
    requires_ticket = True

    async def run(self, args: dict[str, Any], ctx: HandlerContext) -> HandlerResult:
        cmd = str(args.get("command") or "")
        if not cmd.strip():
            return HandlerResult(ok=False, detail="empty command")

        if ctx.dry_run:
            try:
                argv = shlex.split(cmd)
            except ValueError as exc:
                return HandlerResult(ok=False, detail=f"shlex error: {exc}")
            return HandlerResult(
                ok=True,
                detail="dry-run",
                data={"argv": argv, "would_run_in": str(ctx.sandbox.workspace_for(ctx.session_id))},
            )

        start = time.perf_counter()
        result = await ctx.sandbox.run(command=cmd, session_id=ctx.session_id)
        return HandlerResult(
            ok=(result.exit_code == 0),
            duration_ms=int((time.perf_counter() - start) * 1000),
            detail=f"exit={result.exit_code}",
            data={
                "exit_code": result.exit_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "duration_ms": result.duration_ms,
                "workspace": result.workspace,
                "truncated": result.truncated,
            },
        )


__all__ = ["ShellRunHandler"]
