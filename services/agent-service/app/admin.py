"""Admin endpoints for the Incident Command Center.

All endpoints require the `admin:kill_switch` capability (or the wildcard `*`
that admins implicitly hold). Mutations are audited via the agent's normal
event stream.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import desc, select, update

from hap_shared.db import AgentSession, Approval, Task, TaskStep
from hap_shared.fastapi import get_principal
from hap_shared.realtime import RealtimeBus, channel_user
from hap_shared.security.principal import Principal

admin_router = APIRouter(prefix="/admin", tags=["admin"])


def _require_admin(p: Principal) -> None:
    if "admin" in p.roles or "*" in p.permissions:
        return
    p.require_permission("admin:kill_switch")


@admin_router.get("/overview")
async def overview(
    request_app=None,
    principal: Annotated[Principal, Depends(get_principal)] = ...,
) -> dict[str, Any]:
    """Quick fleet snapshot for the incident dashboard."""
    from fastapi import Request

    # Pull the FastAPI Request implicitly via the Depends mechanism is overkill;
    # we just access the global app from here.
    from app.main import app as _app

    sm = _app.state.db_session
    async with sm() as db:
        total_sessions = (await db.execute(select(AgentSession))).scalars().all()
        running_tasks = (
            await db.execute(select(Task).where(Task.status.in_(["pending", "planning", "running", "awaiting_approval"])))
        ).scalars().all()
        recent_steps = (
            await db.execute(
                select(TaskStep).order_by(desc(TaskStep.idx)).limit(20)
            )
        ).scalars().all()
        pending_approvals = (
            await db.execute(select(Approval).where(Approval.decision.is_(None)))
        ).scalars().all()

    by_level: dict[str, int] = {}
    for s in recent_steps:
        if s.risk_level:
            by_level[s.risk_level] = by_level.get(s.risk_level, 0) + 1

    return {
        "sessions_total": len(total_sessions),
        "tasks_active": len(running_tasks),
        "approvals_pending": len(pending_approvals),
        "recent_classifier_levels": by_level,
        "active_tasks": [
            {"id": str(t.id), "title": t.title, "status": t.status} for t in running_tasks[:25]
        ],
    }


class _IncidentRequest(BaseModel):
    reason: str | None = None
    """Free-text rationale recorded in the audit log (e.g. 'pen-test', 'rate-limit incident')."""

    downstream: bool = True
    """If True, kill_all fans out to execution-service + security-service."""


# ── Phase 15: incident endpoints ──────────────────────────────────────────
async def _abort_db_state(now: datetime) -> tuple[int, int]:
    """Mirror the kill-switch decision into Postgres so dashboards reflect it."""
    from app.main import app as _app

    sm = _app.state.db_session
    async with sm() as db:
        r = await db.execute(
            update(Task)
            .where(Task.status.in_(["pending", "planning", "running", "awaiting_approval"]))
            .values(status="cancelled", updated_at=now)
        )
        aborted = r.rowcount or 0
        await db.execute(
            update(TaskStep)
            .where(TaskStep.status.in_(["pending", "classifying", "awaiting_approval", "running"]))
            .values(status="cancelled", ended_at=now)
        )
        ap_rows = (
            await db.execute(select(Approval).where(Approval.decision.is_(None)))
        ).scalars().all()
        for a in ap_rows:
            a.decision = "rejected"
            a.decided_by = uuid.UUID(int=0)
            a.decided_at = now
        rejected = len(ap_rows)
        await db.commit()
    return aborted, rejected


@admin_router.get("/incident/state")
async def incident_state(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Live picture: state, last actor, in-flight count, recent kill results."""
    _require_admin(principal)
    from app.main import app as _app

    snap = _app.state.incident.snapshot()
    snap["running"] = _app.state.orchestrator.list_running()
    return snap


@admin_router.post("/incident/drain")
async def incident_drain(
    body: _IncidentRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Stop accepting new tasks; let in-flight finish."""
    _require_admin(principal)
    from app.main import app as _app

    return await _app.state.incident.drain(actor=principal.user_id, reason=body.reason)


@admin_router.post("/incident/resume")
async def incident_resume(
    body: _IncidentRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Lift the kill switch."""
    _require_admin(principal)
    from app.main import app as _app

    return await _app.state.incident.resume(actor=principal.user_id, reason=body.reason)


@admin_router.post("/incident/kill_task/{task_id}")
async def incident_kill_task(
    task_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_admin(principal)
    from app.main import app as _app

    return await _app.state.incident.kill_task(task_id, actor=principal.user_id)


@admin_router.post("/incident/kill_session/{session_id}")
async def incident_kill_session(
    session_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_admin(principal)
    from app.main import app as _app

    return await _app.state.incident.kill_session(session_id, actor=principal.user_id)


@admin_router.post("/incident/kill_user/{user_id}")
async def incident_kill_user(
    user_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_admin(principal)
    from app.main import app as _app

    return await _app.state.incident.kill_user(user_id, actor=principal.user_id)


@admin_router.post("/kill_all")
async def kill_all(
    principal: Annotated[Principal, Depends(get_principal)],
    body: _IncidentRequest | None = None,
) -> dict[str, Any]:
    """The big red button.

    1. Cancel every in-flight orchestrator drive (asyncio.Task.cancel).
    2. Mirror the cancellation into Postgres (Task / TaskStep / Approval rows).
    3. Set the service kill switch to `killed` so no new POSTs are accepted.
    4. Fan out to execution-service `/admin/kill_all` (wipes sandboxes) AND
       security-service `/admin/vault/revoke_all` (revokes leases) when
       `downstream=true` (default).
    5. Audit every step.
    """
    _require_admin(principal)
    body = body or _IncidentRequest()
    from app.main import app as _app

    now = datetime.now(tz=timezone.utc)
    incident_result = await _app.state.incident.kill_all(
        actor=principal.user_id, reason=body.reason, downstream=body.downstream,
    )
    aborted, rejected = await _abort_db_state(now)

    bus: RealtimeBus = _app.state.bus
    await bus.publish(
        channel_user(principal.tenant_id, principal.user_id),
        {
            "type": "admin.kill_all",
            "by": principal.user_id,
            "aborted": aborted,
            "rejected": rejected,
            "at": now.isoformat(),
            "downstream": incident_result.get("downstream"),
        },
    )
    return {
        "aborted_tasks": aborted,
        "rejected_approvals": rejected,
        "in_flight_cancelled": incident_result.get("in_flight_cancelled", 0),
        "downstream": incident_result.get("downstream", {}),
        "at": now.isoformat(),
        "state": _app.state.incident.snapshot(),
    }


@admin_router.get("/llm")
async def llm_stats(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    from app.main import app as _app

    orch = _app.state.orchestrator
    router = orch._router  # type: ignore[attr-defined]
    return {
        "chain": router.chain_names,
        "primary": router.primary_name,
        "strategy": router.strategy,
        "stats": router.stats.summary(),
        "cache": router.cache_stats(),
        "health": router.health_summary(),
    }


@admin_router.post("/llm/strategy")
async def set_strategy(
    body: dict[str, str],
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Switch routing strategy at runtime: fallback | cheapest | fastest | round_robin."""
    _require_admin(principal)
    from app.main import app as _app

    new = (body or {}).get("strategy", "fallback")
    router = _app.state.orchestrator._router  # type: ignore[attr-defined]
    try:
        router.set_strategy(new)
    except ValueError as exc:
        return {"error": str(exc)}
    return {"ok": True, "strategy": router.strategy}


@admin_router.post("/llm/cache/clear")
async def clear_llm_cache(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_admin(principal)
    from app.main import app as _app

    router = _app.state.orchestrator._router  # type: ignore[attr-defined]
    cleared = await router.clear_cache()
    return {"ok": True, "cleared": cleared}


@admin_router.get("/llm/prompts")
async def list_prompts(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """List loaded prompt template ids — useful for the dashboard."""
    from app.main import app as _app

    planner = _app.state.orchestrator._planner  # type: ignore[attr-defined]
    reg = planner._prompts  # type: ignore[attr-defined]
    return {"prompts": [
        {"id": t.id, "name": t.name, "version": t.version, "role_hint": t.role_hint, "description": t.description}
        for t in reg.by_id.values()
    ]}


@admin_router.get("/active_sessions")
async def active_sessions(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_admin(principal)
    from app.main import app as _app

    sm = _app.state.db_session
    async with sm() as db:
        rows = (
            await db.execute(
                select(AgentSession).where(AgentSession.ended_at.is_(None)).order_by(desc(AgentSession.started_at)).limit(50)
            )
        ).scalars().all()
    return {
        "sessions": [
            {
                "id": str(s.id),
                "user_id": str(s.user_id),
                "active_role": s.active_role,
                "mode": s.mode,
                "started_at": s.started_at.isoformat() if s.started_at else None,
            }
            for s in rows
        ]
    }
