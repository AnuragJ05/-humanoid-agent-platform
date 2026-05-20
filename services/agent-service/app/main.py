"""Agent Service entrypoint."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, desc
from sse_starlette.sse import EventSourceResponse

from hap_shared.config import get_settings
from hap_shared.db import AgentSession, IdentityResolver, Task, TaskStep
from hap_shared.db.session import get_engine, get_sessionmaker
from hap_shared.fastapi import create_app, get_principal
from hap_shared.logging import get_logger
from hap_shared.realtime import RealtimeBus, channel_user
from hap_shared.security.jwt import mint_internal_jwt
from hap_shared.security.principal import Principal

from app.admin import admin_router
from app.application.chat_llm_hints import augment_chat_messages_with_live_hints
from app.application.orchestrator import Orchestrator
from app.domain.llm import LLMMessage, health_loop
from app.incident import DownstreamKill, IncidentController, is_new_task_post
from app.scenarios import SCENARIOS, by_id


_log = get_logger("hap.agent.main")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = get_engine()
    sm = get_sessionmaker(engine)
    bus = RealtimeBus()
    app.state.db_engine = engine
    app.state.db_session = sm
    app.state.bus = bus
    app.state.identity = IdentityResolver(sm)
    orch = Orchestrator(sessionmaker=sm, bus=bus)
    app.state.orchestrator = orch

    # Phase 15: incident controller + downstream kill fanout.
    settings = get_settings()

    def _mint_for(audience: str, request_id: str) -> str:
        return mint_internal_jwt(
            secret=settings.internal_jwt_secret,
            alg=settings.internal_jwt_alg,
            sub="agent-service",
            tenant_id="default",
            roles=["admin"],
            permissions=["*"],
            issuer=f"hap://{settings.service_name}",
            audience=audience,
            request_id=request_id,
            ttl_seconds=settings.internal_jwt_ttl_seconds,
        )

    downstream = DownstreamKill(
        execution_url=settings.execution_service_url,
        security_url=settings.security_service_url,
        mint_jwt=_mint_for,
    )

    async def _audit(action: str, target: str, payload: dict[str, Any]) -> None:
        # Best-effort audit POST; never blocks the kill switch.
        try:
            import httpx as _httpx

            token = _mint_for("audit-service", str(uuid.uuid4()))
            async with _httpx.AsyncClient(timeout=5.0) as c:
                await c.post(
                    f"{settings.audit_service_url}/events",
                    json={
                        "actor_kind": "system",
                        "action": action,
                        "target": target,
                        "payload": payload,
                    },
                    headers={"X-Internal-Token": token},
                )
        except Exception:
            pass

    app.state.incident = IncidentController(
        orchestrator=orch, audit=_audit, downstream=downstream,
    )

    # Background LLM provider health checker.
    health_task = asyncio.create_task(
        health_loop(orch._router._chain, orch._router.health)  # type: ignore[attr-defined]
    )
    app.state.llm_health_task = health_task
    try:
        yield
    finally:
        health_task.cancel()
        await app.state.orchestrator.aclose()
        await bus.aclose()
        await engine.dispose()


app = create_app(
    service_name="agent-service",
    version="0.2.0",
    description="Multi-agent orchestrator with HITL approvals + incident control.",
    extra_lifespan=_lifespan,
)
app.include_router(admin_router)


# ── Phase 15: kill-switch middleware ──────────────────────────────────────
@app.middleware("http")
async def _incident_kill_switch(request: Request, call_next):
    """Reject new task POSTs while the controller is draining / killed.

    Admin endpoints (resume/state/kill_*) are always allowed so operators
    can lift the switch via the normal API. In-flight tasks are unaffected.
    """
    state = getattr(app.state, "incident", None)
    if state is not None and not state.is_accepting_new_tasks():
        path = request.url.path
        if not path.startswith("/admin/") and is_new_task_post(request.method, path):
            from fastapi.responses import JSONResponse

            snap = state.snapshot()
            return JSONResponse(
                status_code=503,
                content={
                    "error": "kill_switch_active",
                    "state": snap["state"],
                    "last_actor": snap["last_actor"],
                    "last_reason": snap["last_reason"],
                    "changed_at": snap["changed_at"],
                    "message": "agent-service is not accepting new tasks; ask an admin to /admin/incident/resume",
                },
                headers={"Retry-After": "30"},
            )
    return await call_next(request)


class StartTaskRequest(BaseModel):
    goal: str
    role: str = "engineer"
    require_user_approval: bool = Field(
        default=False,
        description="When true, never use the classifier auto-run path — each step waits for human approval.",
    )
    client_hints: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Optional browser/OS hints from the UI (e.g. os=Windows). Used so the planner "
            "does not schedule Linux sandbox shell.run for operator-local desktop paths."
        ),
    )


@app.post("/sessions")
async def create_session(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, str]:
    sm = app.state.db_session
    identity: IdentityResolver = app.state.identity
    tenant_uuid, user_uuid = await identity.resolve(principal)
    sid = uuid.uuid4()
    async with sm() as db:
        sess = AgentSession(id=sid, tenant_id=tenant_uuid, user_id=user_uuid)
        db.add(sess)
        await db.commit()
    return {"session_id": str(sid), "user_id": principal.user_id}


@app.post("/sessions/{session_id}/messages")
async def start_task(
    session_id: str,
    body: StartTaskRequest,
    principal: Annotated[Principal, Depends(get_principal)],
):
    """Kick off orchestration; remaining work continues in a background task.

    The first orchestrator event (``task.created``) is returned in the JSON
    body so the UI can render it even if the WebSocket missed the Redis pub
    (reconnect gap, double-close, etc.). Later events still flow via WebSocket.
    """
    orch: Orchestrator = app.state.orchestrator
    fut_holder: dict[str, asyncio.Task[Any] | None] = {"fut": None}

    agen = orch.start(
        principal=principal,
        session_id=session_id,
        goal=body.goal,
        role=body.role,
        require_user_approval=body.require_user_approval,
        client_hints=body.client_hints,
    )

    try:
        first_evt = await agen.__anext__()
    except StopAsyncIteration:
        return {"status": "started", "session_id": session_id, "first_event": None}
    except Exception as exc:
        _log.exception("session.start_failed", session_id=session_id, error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    async def _drive_rest() -> None:
        captured_id: str | None = None
        if first_evt.get("type") == "task.created":
            captured_id = str(first_evt.get("task_id"))
        try:
            fut_inst = fut_holder["fut"]
            if captured_id and fut_inst is not None:
                orch.track_task(
                    task_id=captured_id,
                    session_id=session_id,
                    user_id=principal.user_id,
                    tenant_id=principal.tenant_id,
                    future=fut_inst,
                )
            async for evt in agen:
                if captured_id is None and evt.get("type") == "task.created":
                    captured_id = str(evt.get("task_id"))
                    if fut_holder["fut"] is not None and captured_id:
                        orch.track_task(
                            task_id=captured_id,
                            session_id=session_id,
                            user_id=principal.user_id,
                            tenant_id=principal.tenant_id,
                            future=fut_holder["fut"],
                        )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log.exception(
                "session.drive_failed",
                session_id=session_id,
                task_id=captured_id,
                error=str(exc),
            )
            bus: RealtimeBus = app.state.bus
            await bus.publish(
                channel_user(principal.tenant_id, principal.user_id),
                {
                    "type": "task.failed",
                    "task_id": captured_id or "unknown",
                    "reason": str(exc),
                },
            )

    fut = asyncio.create_task(_drive_rest())
    fut_holder["fut"] = fut
    return {"status": "started", "session_id": session_id, "first_event": first_evt}


@app.get("/scenarios")
async def list_scenarios(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    return {
        "scenarios": [
            {
                "id": s.id,
                "title": s.title,
                "role": s.role,
                "goal": s.goal,
                "description": s.description,
                "expected": s.expected,
            }
            for s in SCENARIOS
        ]
    }


@app.post("/scenarios/{scenario_id}/run")
async def run_scenario(
    scenario_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    import asyncio

    sc = by_id(scenario_id)
    if sc is None:
        return {"error": "scenario_not_found", "id": scenario_id}

    sm = app.state.db_session
    identity: IdentityResolver = app.state.identity
    tenant_uuid, user_uuid = await identity.resolve(principal)
    sid = uuid.uuid4()
    async with sm() as db:
        sess = AgentSession(id=sid, tenant_id=tenant_uuid, user_id=user_uuid, active_role=sc.role)
        db.add(sess)
        await db.commit()

    orch: Orchestrator = app.state.orchestrator
    fut: asyncio.Task[Any] | None = None

    async def _drive() -> None:
        captured_id: str | None = None
        try:
            async for evt in orch.start(
                principal=principal,
                session_id=str(sid),
                goal=sc.goal,
                role=sc.role,
            ):
                if captured_id is None and evt.get("type") == "task.created":
                    captured_id = str(evt.get("task_id"))
                    if fut is not None and captured_id:
                        orch.track_task(
                            task_id=captured_id,
                            session_id=str(sid),
                            user_id=principal.user_id,
                            tenant_id=principal.tenant_id,
                            future=fut,
                        )
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    fut = asyncio.create_task(_drive())
    return {"status": "started", "session_id": str(sid), "scenario": scenario_id, "goal": sc.goal, "role": sc.role}


@app.get("/tasks")
async def list_tasks(
    principal: Annotated[Principal, Depends(get_principal)],
    limit: int = 50,
) -> dict[str, Any]:
    sm = app.state.db_session
    async with sm() as db:
        rows = await db.scalars(select(Task).order_by(desc(Task.created_at)).limit(limit))
        tasks = list(rows)
    return {
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "goal": t.goal,
                "status": t.status,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "session_id": str(t.session_id),
            }
            for t in tasks
        ]
    }


class CompletionRequest(BaseModel):
    """Single-shot LLM completion via the router (cache + retry + strategy)."""

    messages: list[dict[str, str]] = Field(min_length=1)
    json_mode: bool = False
    use_cache: bool = True


@app.post("/llm/complete")
async def llm_complete(
    body: CompletionRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    orch: Orchestrator = app.state.orchestrator
    msgs = [LLMMessage(role=m["role"], content=m.get("content", "")) for m in body.messages]
    text = await orch._router.complete(  # type: ignore[attr-defined]
        msgs, json_mode=body.json_mode, use_cache=body.use_cache,
    )
    return {
        "text": text,
        "primary": orch._router.primary_name,  # type: ignore[attr-defined]
        "strategy": orch._router.strategy,  # type: ignore[attr-defined]
        "cache": orch._router.cache_stats(),  # type: ignore[attr-defined]
    }


class StreamRequest(BaseModel):
    messages: list[dict[str, str]] = Field(min_length=1)
    json_mode: bool = False
    chat_live_hints: bool = Field(
        default=False,
        description=(
            "When true, prepend read-only live snapshots for matching questions: "
            "`execution:docker.read` (container counts/lists), `connector:github.read` "
            "(`list_my_repos` or `repo_architecture_scan` for repo architecture summaries), "
            "`connector:desktop.read` (bridge status)."
        ),
    )


@app.post("/llm/stream")
async def llm_stream(
    body: StreamRequest,
    principal: Annotated[Principal, Depends(get_principal)],
):
    """Server-Sent Events stream of LLMChunk JSON. Compatible with EventSource.

    Each event carries one chunk:
      data: {"kind":"text", "text":"..."}
      data: {"kind":"tool_call", "id":"...", "name":"...", "args":{...}}
      data: {"kind":"stop", "finish_reason":"stop"}

    Chat may prepend read-only live snapshots when ``chat_live_hints`` is enabled: Docker summaries,
    GitHub repo lists or per-repo architecture scans, and desktop bridge status — see ``StreamRequest.chat_live_hints``.
    """
    orch: Orchestrator = app.state.orchestrator
    msgs = [LLMMessage(role=m["role"], content=m.get("content", "")) for m in body.messages]
    msgs = await augment_chat_messages_with_live_hints(
        orch=orch,
        principal=principal,
        messages=msgs,
        hints_enabled=body.chat_live_hints,
    )

    async def _events() -> AsyncIterator[dict[str, Any]]:
        try:
            async for chunk in orch._router.complete_stream(  # type: ignore[attr-defined]
                msgs, json_mode=body.json_mode,
            ):
                payload: dict[str, Any] = {"kind": chunk.kind}
                if chunk.kind == "text":
                    payload["text"] = chunk.text
                elif chunk.kind in {"tool_call", "tool_call_delta"}:
                    payload["id"] = chunk.tool_call_id
                    payload["name"] = chunk.tool_call_name
                    payload["args_json"] = chunk.tool_call_args_json
                elif chunk.kind == "stop":
                    payload["finish_reason"] = chunk.finish_reason
                yield {"event": chunk.kind, "data": json.dumps(payload)}
        except Exception as exc:
            yield {
                "event": "error",
                "data": json.dumps({"kind": "error", "detail": str(exc)}),
            }

    return EventSourceResponse(_events())


@app.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    sm = app.state.db_session
    async with sm() as db:
        t = await db.get(Task, uuid.UUID(task_id))
        if t is None:
            return {"error": "not_found"}
        steps = await db.scalars(
            select(TaskStep).where(TaskStep.task_id == t.id).order_by(TaskStep.idx)
        )
        steps_list = list(steps)
    return {
        "id": str(t.id),
        "title": t.title,
        "goal": t.goal,
        "status": t.status,
        "plan": t.plan,
        "steps": [
            {
                "idx": s.idx,
                "action": s.action,
                "args": s.args,
                "status": s.status,
                "risk_level": s.risk_level,
                "risk_score": s.risk_score,
                "risk_reasons": s.risk_reasons,
                "result": s.result,
            }
            for s in steps_list
        ],
    }


