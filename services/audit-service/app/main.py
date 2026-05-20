"""Audit Service — append-only, hash-chained log persisted in Postgres."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Any, AsyncIterator

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy import desc, select

from hap_shared.db import AuditEvent, IdentityResolver
from hap_shared.db.session import get_engine, get_sessionmaker
from hap_shared.fastapi import create_app, get_principal
from hap_shared.security.principal import Principal


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    import os
    from app.export import export_loop

    engine = get_engine()
    sm = get_sessionmaker(engine)
    app.state.db_session = sm
    app.state.identity = IdentityResolver(sm)
    app.state.append_lock = asyncio.Lock()

    interval = int(os.getenv("HAP_AUDIT_EXPORT_INTERVAL_SECONDS", "86400"))
    export_task = asyncio.create_task(export_loop(sm, interval_seconds=interval))
    app.state.export_task = export_task
    try:
        yield
    finally:
        export_task.cancel()
        await engine.dispose()


app = create_app(
    service_name="audit-service",
    version="0.1.0",
    description="Tamper-evident, hash-chained audit log.",
    extra_lifespan=_lifespan,
)

_GENESIS = "0" * 64


class AuditIn(BaseModel):
    actor_kind: str = Field(pattern=r"^(user|agent|system)$")
    actor_id: str | None = None
    action: str
    target: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = None
    trace_id: str | None = None
    task_step_id: str | None = None


def _next_hash(prev: str, record: dict[str, Any]) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(prev.encode() + canonical).hexdigest()


@app.post("/events")
async def append_event(
    body: AuditIn,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    sm = app.state.db_session
    lock: asyncio.Lock = app.state.append_lock
    identity: IdentityResolver = app.state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    actor_uuid = _uuid_or_none(body.actor_id)
    step_uuid = _uuid_or_none(body.task_step_id)
    at = datetime.now(tz=timezone.utc)
    async with lock, sm() as db:
        last = await db.scalar(select(AuditEvent).order_by(desc(AuditEvent.at)).limit(1))
        prev = last.this_hash if last else _GENESIS
        # Hash record uses EXACT stringified values that get stored, so /verify
        # can recompute deterministically.
        record_for_hash = {
            "tenant_id": str(tenant_uuid),
            "actor_id": str(actor_uuid) if actor_uuid else None,
            "actor_kind": body.actor_kind,
            "action": body.action,
            "target": body.target,
            "payload": body.payload,
            "request_id": body.request_id,
            "trace_id": body.trace_id,
            "task_step_id": str(step_uuid) if step_uuid else None,
            "at": at.isoformat(),
        }
        this_hash = _next_hash(prev, record_for_hash)
        ev = AuditEvent(
            tenant_id=tenant_uuid,
            actor_id=actor_uuid,
            actor_kind=body.actor_kind,
            action=body.action,
            target=body.target,
            payload=body.payload,
            request_id=body.request_id,
            trace_id=body.trace_id,
            task_step_id=step_uuid,
            prev_hash=prev,
            this_hash=this_hash,
            at=at,
        )
        db.add(ev)
        await db.commit()
        await db.refresh(ev)

    return {
        "id": str(ev.id),
        "prev_hash": ev.prev_hash,
        "this_hash": ev.this_hash,
        "at": ev.at.isoformat() if ev.at else None,
    }


@app.post("/_demo_tamper")
async def demo_tamper(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """DEMO ONLY: flip one byte of the most recent audit event's payload.

    Used to prove the verifier catches tampering. Admin-only.
    """
    if "admin" not in principal.roles and "*" not in principal.permissions:
        return {"error": "admin only"}
    sm = app.state.db_session
    from sqlalchemy import desc, select

    async with sm() as db:
        ev = (
            await db.execute(select(AuditEvent).order_by(desc(AuditEvent.at)).limit(1))
        ).scalar_one_or_none()
        if not ev:
            return {"error": "no events to tamper"}
        # Mutate payload while leaving this_hash unchanged → next /verify call detects it.
        new_payload = dict(ev.payload or {})
        new_payload["__tampered_at__"] = "demo"
        ev.payload = new_payload
        await db.commit()
        return {"tampered_id": str(ev.id), "action": ev.action}


@app.get("/verify")
async def verify_chain(
    principal: Annotated[Principal, Depends(get_principal)],
    limit: int = 5000,
) -> dict[str, Any]:
    """Walk the audit chain and detect tampering.

    For each row, recompute `this_hash = sha256(prev_hash || canonical_json(record))`.
    Returns the first divergence (if any) and the verified count.
    """
    principal.require_permission("audit:read")
    sm = app.state.db_session
    from sqlalchemy import select

    async with sm() as db:
        rows = list(
            (
                await db.execute(
                    select(AuditEvent).order_by(AuditEvent.at).limit(limit)
                )
            ).scalars().all()
        )

    verified = 0
    first_break: dict[str, Any] | None = None
    for r in rows:
        record_for_hash = {
            "tenant_id": str(r.tenant_id),
            "actor_id": str(r.actor_id) if r.actor_id else None,
            "actor_kind": r.actor_kind,
            "action": r.action,
            "target": r.target,
            "payload": r.payload,
            "request_id": r.request_id,
            "trace_id": r.trace_id,
            "task_step_id": str(r.task_step_id) if r.task_step_id else None,
            "at": r.at.isoformat() if r.at else None,
        }
        recomputed = _next_hash(r.prev_hash, record_for_hash)
        if recomputed != r.this_hash:
            first_break = {
                "id": str(r.id),
                "expected": recomputed,
                "stored": r.this_hash,
                "at": r.at.isoformat() if r.at else None,
                "action": r.action,
            }
            break
        verified += 1

    return {
        "verified": verified,
        "total_examined": len(rows),
        "ok": first_break is None,
        "first_break": first_break,
    }


@app.post("/export")
async def export_now(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """On-demand Merkle-root export — useful for demos and manual SOC2 runs."""
    principal.require_permission("audit:read")
    from datetime import timedelta

    from app.export import _export_once

    return await _export_once(app.state.db_session, interval=timedelta(days=365))


@app.get("/events")
async def list_events(
    principal: Annotated[Principal, Depends(get_principal)],
    limit: int = 100,
) -> dict[str, Any]:
    principal.require_permission("audit:read")
    sm = app.state.db_session
    async with sm() as db:
        rows = await db.scalars(select(AuditEvent).order_by(desc(AuditEvent.at)).limit(limit))
        out = list(rows)
    return {
        "events": [
            {
                "id": str(e.id),
                "actor_kind": e.actor_kind,
                "action": e.action,
                "target": e.target,
                "payload": e.payload,
                "at": e.at.isoformat() if e.at else None,
                "prev_hash": e.prev_hash,
                "this_hash": e.this_hash,
            }
            for e in out
        ]
    }


def _uuid_or_none(s: str | None) -> uuid.UUID | None:
    if not s:
        return None
    try:
        return uuid.UUID(s)
    except (ValueError, TypeError):
        return None
