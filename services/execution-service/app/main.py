"""Execution Service — runs tools inside a sandbox, gated by ExecutionTickets.

Capabilities are dispatched through the `handlers` registry. Each handler
decides whether it requires a verified ticket (mutators) or runs gated only
by RBAC (read-only).

Endpoints:
    GET  /capabilities            list registered capabilities + ticket requirement
    GET  /workspaces              list per-session sandbox workspaces
    GET  /workspaces/{sid}/tree   recursive listing inside a workspace
    DELETE /workspaces/{sid}      cleanup a workspace
    GET  /runs                    recent run history
    POST /run                     dispatch one capability
    POST /run/stream              SSE: stream stdout/stderr live (shell.run only)
"""

from __future__ import annotations

import json as _json
import time
import uuid
from contextlib import asynccontextmanager
from hashlib import sha256
from typing import Annotated, Any, AsyncIterator

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from hap_shared.errors import ApprovalRequiredError, NotFoundError, ValidationError
from hap_shared.fastapi import create_app, get_principal
from hap_shared.security.principal import Principal

from app.audit import AuditClient
from app.handlers import HandlerContext, registry
from app.history import RunHistory
from app.sandbox import Sandbox
from app.ticket_verifier import TicketVerifier


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.sandbox = Sandbox(timeout_seconds=120)
    app.state.verifier = TicketVerifier()
    app.state.audit = AuditClient()
    app.state.history = RunHistory()
    try:
        yield
    finally:
        await app.state.audit.aclose()


app = create_app(
    service_name="execution-service",
    version="0.2.0",
    description="Sandboxed tool runner with ticket-gated execution + handler registry.",
    extra_lifespan=_lifespan,
)


class RunRequest(BaseModel):
    capability: str
    args: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False


# ── inspection ─────────────────────────────────────────────────────────────
@app.get("/capabilities")
async def list_capabilities(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    return {
        "capabilities": [
            {
                "capability": getattr(h, "capability", "unknown"),
                "aliases": list(getattr(h, "aliases", ()) or ()),
                "requires_ticket": bool(getattr(h, "requires_ticket", True)),
                "handler": h.__class__.__name__,
            }
            for h in registry.all()
        ]
    }


@app.get("/workspaces")
async def list_workspaces(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    return {"workspaces": app.state.sandbox.list_workspaces()}


@app.get("/workspaces/{session_id}/tree")
async def workspace_tree(
    session_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
    limit: int = 500,
) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "tree": app.state.sandbox.workspace_tree(session_id, max_entries=max(1, min(limit, 5000))),
    }


@app.delete("/workspaces/{session_id}")
async def delete_workspace(
    session_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    n = app.state.sandbox.cleanup(session_id)
    return {"deleted": bool(n), "session_id": session_id}


class _KillAllBody(BaseModel):
    actor: str | None = None
    reason: str | None = None


@app.post("/admin/kill_all")
async def admin_kill_all(
    body: _KillAllBody,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Wipe every per-session sandbox workspace.

    Called by `agent-service`'s incident kill_all so we erase any state a
    runaway shell command may have left around. Requires `admin:kill_switch`.
    Subprocesses spawned by previous /run calls have already returned because
    we use `asyncio.wait_for` with a per-call timeout, so we don't track PIDs.
    """
    if "*" not in principal.permissions and "admin" not in principal.roles:
        principal.require_permission("admin:kill_switch")

    sandbox: Sandbox = app.state.sandbox
    workspaces = sandbox.list_workspaces()
    deleted = 0
    for ws in workspaces:
        deleted += sandbox.cleanup(ws["session_id"])

    actor = body.actor or principal.user_id
    app.state.audit.fire_and_forget(
        principal=principal,
        capability="admin:kill_switch",
        ok=True,
        detail=f"wiped {deleted} workspace(s)",
        request_id=str(uuid.uuid4()),
        payload={"workspaces_wiped": deleted, "actor": actor, "reason": body.reason},
    )
    return {"workspaces_wiped": deleted, "actor": actor, "reason": body.reason}


@app.get("/runs")
async def list_runs(
    principal: Annotated[Principal, Depends(get_principal)],
    limit: int = 100,
) -> dict[str, Any]:
    return {"runs": app.state.history.list(limit=max(1, min(limit, 500)))}


# ── ticket gate (shared) ───────────────────────────────────────────────────
async def _verify_ticket(args: dict[str, Any], header_value: str) -> None:
    try:
        ticket = _json.loads(header_value)
    except _json.JSONDecodeError as exc:
        raise ValidationError("Malformed execution ticket") from exc
    h = sha256(_json.dumps(args, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    await app.state.verifier.verify(ticket, expected_args_hash=h)


# ── /run ───────────────────────────────────────────────────────────────────
@app.post("/run")
async def run(
    body: RunRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    x_execution_ticket: Annotated[str | None, Header(alias="X-Execution-Ticket")] = None,
):
    principal.require_permission(body.capability)

    handler = registry.matches(body.capability)
    if handler is None:
        raise NotFoundError(f"No handler for capability: {body.capability}")

    if getattr(handler, "requires_ticket", True) and not body.dry_run:
        if not x_execution_ticket:
            raise ApprovalRequiredError(
                "Mutation requires a signed execution ticket",
                details={"capability": body.capability},
            )
        await _verify_ticket(body.args, x_execution_ticket)

    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    ctx = HandlerContext(
        sandbox=app.state.sandbox,
        session_id=str(body.args.get("session_id") or "default"),
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        request_id=request_id,
        dry_run=bool(body.dry_run),
    )

    start = time.perf_counter()
    result = await handler.run(body.args, ctx)
    duration_ms = result.duration_ms or int((time.perf_counter() - start) * 1000)
    payload = {**result.as_dict(), "capability": body.capability, "request_id": request_id}

    rec = app.state.history.record(
        capability=body.capability,
        args=body.args,
        ok=result.ok,
        duration_ms=duration_ms,
        detail=result.detail,
        user_id=principal.user_id,
        request_id=request_id,
        dry_run=ctx.dry_run,
        output_preview=_preview(result.data),
        extra={"handler": handler.__class__.__name__},
    )

    app.state.audit.fire_and_forget(
        principal=principal,
        capability=body.capability,
        ok=result.ok,
        detail=result.detail,
        request_id=request_id,
        payload={"args_summary": rec.args_summary, "dry_run": ctx.dry_run, "duration_ms": duration_ms},
    )
    return payload


# ── /run/stream (shell.run only — others use /run) ─────────────────────────
@app.post("/run/stream")
async def run_stream(
    body: RunRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    x_execution_ticket: Annotated[str | None, Header(alias="X-Execution-Ticket")] = None,
):
    if body.capability != "execution:shell.run":
        raise HTTPException(status_code=400, detail="streaming is only supported for execution:shell.run")
    principal.require_permission(body.capability)

    if not body.dry_run:
        if not x_execution_ticket:
            raise ApprovalRequiredError(
                "Mutation requires a signed execution ticket",
                details={"capability": body.capability},
            )
        await _verify_ticket(body.args, x_execution_ticket)

    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    cmd = str(body.args.get("command") or "")
    session_id = str(body.args.get("session_id") or "default")
    sandbox: Sandbox = app.state.sandbox

    async def _events() -> AsyncIterator[dict[str, Any]]:
        if body.dry_run:
            import shlex

            yield {"event": "dry_run", "data": _json.dumps({"argv": shlex.split(cmd)})}
            yield {"event": "exit", "data": _json.dumps({"exit_code": 0, "duration_ms": 0, "truncated": False})}
            return

        last_exit: int | None = None
        last_dur: int = 0
        last_truncated = False
        try:
            async for item in sandbox.run_stream(command=cmd, session_id=session_id):
                if item.get("type") == "exit":
                    last_exit = int(item.get("exit_code", 0))
                    last_dur = int(item.get("duration_ms", 0))
                    last_truncated = bool(item.get("truncated", False))
                    yield {"event": "exit", "data": _json.dumps(item)}
                else:
                    yield {"event": item.get("stream", "out"), "data": _json.dumps(item)}
        except Exception as exc:
            yield {"event": "error", "data": _json.dumps({"detail": str(exc)})}

        # Persist a history row even for streamed runs so the UI table updates.
        app.state.history.record(
            capability=body.capability,
            args=body.args,
            ok=(last_exit == 0),
            duration_ms=last_dur,
            detail=f"exit={last_exit}",
            user_id=principal.user_id,
            request_id=request_id,
            dry_run=False,
            output_preview="(streamed)",
            extra={"handler": "ShellRunHandler", "truncated": last_truncated},
        )

    return EventSourceResponse(_events())


# ── helpers ────────────────────────────────────────────────────────────────
def _preview(data: dict[str, Any]) -> str:
    """Pull a short human-friendly preview from handler data for the history UI."""
    if not isinstance(data, dict):
        return ""
    for key in ("stdout", "log", "diff", "show", "preview"):
        v = data.get(key)
        if isinstance(v, str) and v.strip():
            return v[:300]
    if "pods" in data:
        return f"{len(data['pods'])} pod(s)"
    if "deployments" in data:
        return f"{len(data['deployments'])} deployment(s)"
    if "commits" in data:
        return f"{len(data['commits'])} commit(s)"
    if "files" in data:
        return f"{len(data['files'])} file(s)"
    if "would_run_in" in data:
        return f"dry-run in {data['would_run_in']}"
    return ""
