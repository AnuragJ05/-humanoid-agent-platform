"""execution:docker.read — read-only Docker engine queries (no ExecutionTicket).

Uses the shared sandbox subprocess (same PATH / socket mounts as execution:shell.run)
but runs only fixed, non-user-controlled commands defined in this handler.
"""

from __future__ import annotations

import time
from typing import Any

from app.handlers.base import HandlerContext, HandlerResult


def _running_count(stdout: str) -> int | None:
    tokens = (stdout or "").replace("\u00a0", " ").split()
    if not tokens:
        return None
    try:
        return int(tokens[-1])
    except ValueError:
        return None


class DockerReadHandler:
    capability = "execution:docker.read"
    requires_ticket = False

    async def run(self, args: dict[str, Any], ctx: HandlerContext) -> HandlerResult:
        if ctx.dry_run:
            return HandlerResult(ok=True, detail="dry-run", data={"would_query": "docker"})
        session_id = str(args.get("session_id") or ctx.session_id or "default")
        action = str(args.get("action") or "summary").lower()
        start = time.perf_counter()

        cnt_res = await ctx.sandbox.run(
            session_id=session_id,
            command="docker ps -q 2>/dev/null | wc -l",
        )
        n = _running_count(cnt_res.stdout or "")

        if action == "count_running":
            duration_ms = int((time.perf_counter() - start) * 1000)
            stderr = (cnt_res.stderr or "").strip()
            ok = cnt_res.exit_code == 0 and n is not None
            return HandlerResult(
                ok=ok,
                detail=f"docker count_running exit={cnt_res.exit_code}",
                duration_ms=duration_ms,
                data={
                    "action": action,
                    "running_container_count": n,
                    "stdout": cnt_res.stdout or "",
                    "stderr": stderr,
                },
            )

        cmd_ps = (
            'docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Image}}" 2>&1 | '
            "head -n 50"
        )
        ps_res = await ctx.sandbox.run(session_id=session_id, command=cmd_ps)

        duration_ms = int((time.perf_counter() - start) * 1000)
        stderr_parts = [(cnt_res.stderr or "").strip(), (ps_res.stderr or "").strip()]
        stderr = "\n".join(filter(None, stderr_parts))
        stdout = (ps_res.stdout or "").strip()
        ok = bool(stdout) or ps_res.exit_code == 0 or n is not None

        return HandlerResult(
            ok=ok,
            detail=f"docker {action}",
            duration_ms=duration_ms,
            data={
                "action": action,
                "running_container_count": n,
                "ps_stdout": ps_res.stdout or "",
                "count_stdout": cnt_res.stdout or "",
                "stderr": stderr,
                "docker_exit_codes": {"count_cmd": cnt_res.exit_code, "ps_cmd": ps_res.exit_code},
            },
        )


__all__ = ["DockerReadHandler"]
