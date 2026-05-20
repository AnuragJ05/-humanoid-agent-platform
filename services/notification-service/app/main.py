"""Notification Service — fan-out for approvals, alerts, results.

Two entrypoints:

POST /notify
    Backwards-compatible. Caller specifies a single channel and pre-rendered
    subject/body. Useful for ad-hoc alerts.

POST /notify/event
    Caller passes an event name + context. The renderer fills the template,
    the router picks channels by event/severity, and each channel is invoked
    with retries. Every attempt is logged + best-effort audited.

GET  /channels
    List channel adapters and which ones are live.

GET  /deliveries
    Recent delivery attempts (in-memory ring buffer, newest first).

GET  /events
    Template events the service knows how to render.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from hap_shared.errors import NotFoundError, ValidationError
from hap_shared.fastapi import create_app, get_principal
from hap_shared.logging import get_logger
from hap_shared.realtime import RealtimeBus
from hap_shared.security.principal import Principal

from app.channels.base import Channel, NotificationEnvelope, Severity
from app.channels.email import EmailChannel
from app.channels.slack import SlackChannel
from app.channels.teams import TeamsChannel
from app.channels.ws import WSChannel
from app.delivery import (
    AuditClient,
    DeliveryRecorder,
    deliver,
    max_retries_from_env,
)
from app.renderer import TemplateRenderer
from app.routing import Router

_log = get_logger("hap.notify")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    bus = RealtimeBus()
    audit = AuditClient()
    channels: dict[str, Channel] = {
        "slack": SlackChannel(),
        "teams": TeamsChannel(),
        "email": EmailChannel(),
        "ws":    WSChannel(bus=bus),
    }
    app.state.bus = bus
    app.state.audit = audit
    app.state.channels = channels
    app.state.renderer = TemplateRenderer()
    app.state.router = Router()
    app.state.recorder = DeliveryRecorder(audit_client=audit)
    app.state.max_retries = max_retries_from_env()
    try:
        yield
    finally:
        for c in channels.values():
            close = getattr(c, "aclose", None)
            if close is not None:
                try:
                    await close()
                except Exception:  # pragma: no cover - shutdown path
                    pass
        await audit.aclose()
        await bus.aclose()


app = create_app(
    service_name="notification-service",
    version="0.2.0",
    description="Notification fan-out (Slack/Teams/Email/WS) with templates + delivery audit.",
    extra_lifespan=_lifespan,
)


# ── Schemas ────────────────────────────────────────────────────────────────
class NotifyRequest(BaseModel):
    """Backwards-compatible single-channel notify."""

    channel: Literal["slack", "teams", "email", "ws"]
    target: str
    title: str
    body: str
    severity: Severity = "info"
    event: str = "alert.generic"


class EventRequest(BaseModel):
    """Render + route by event."""

    event: str
    severity: Severity = "info"
    context: dict[str, Any] = Field(default_factory=dict)
    channels: list[str] | None = None
    """Force a specific channel set. If omitted, the router decides."""

    targets: dict[str, str] = Field(default_factory=dict)
    """Per-channel target override, e.g. {"slack": "#hap-incidents", "email": "ops@x.io"}."""


# ── Routes ─────────────────────────────────────────────────────────────────
@app.get("/channels")
async def list_channels(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    chans: dict[str, Channel] = app.state.channels
    return {
        "channels": [
            {"name": c.name, "live": bool(getattr(c, "live", False))}
            for c in chans.values()
        ]
    }


@app.get("/events")
async def list_events(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    renderer: TemplateRenderer = app.state.renderer
    return {"events": renderer.list_events()}


@app.get("/deliveries")
async def list_deliveries(
    principal: Annotated[Principal, Depends(get_principal)],
    limit: int = 100,
) -> dict[str, Any]:
    recorder: DeliveryRecorder = app.state.recorder
    return {"deliveries": recorder.list(limit=max(1, min(limit, 1000)))}


@app.post("/notify")
async def notify(
    body: NotifyRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    chans: dict[str, Channel] = app.state.channels
    channel = chans.get(body.channel)
    if channel is None:
        raise NotFoundError(f"unknown channel: {body.channel}")

    envelope = NotificationEnvelope(
        target=body.target,
        subject=body.title,
        body_text=body.body,
        severity=body.severity,
        event=body.event,
        context={"source": principal.user_id},
        request_id=principal.request_id,
        tenant_id=principal.tenant_id,
    )
    result, attempts = await deliver(
        channel=channel, envelope=envelope, max_retries=app.state.max_retries
    )
    record = app.state.recorder.record(
        envelope=envelope, result=result, attempts=attempts, principal=principal,
    )
    return {"status": "ok" if result.ok else "failed", "delivery": record.id, "attempts": attempts}


@app.post("/notify/event")
async def notify_event(
    body: EventRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    renderer: TemplateRenderer = app.state.renderer
    router: Router = app.state.router
    chans: dict[str, Channel] = app.state.channels

    if not renderer.has_event(body.event) and body.event not in chans:
        # Allow ad-hoc events too — fall back to subject from context.
        if not body.context.get("subject"):
            raise ValidationError(f"unknown template event: {body.event}")

    rendered = renderer.render(body.event, body.context)

    selected: list[str] = []
    if body.channels is not None:
        selected = [c for c in body.channels if c in chans]
    if not selected:
        selected = router.route(
            event=body.event, severity=body.severity, available=chans.keys(),
        )

    deliveries: list[dict[str, Any]] = []
    for ch_name in selected:
        channel = chans[ch_name]
        target = body.targets.get(ch_name, _default_target(ch_name, principal))
        envelope = NotificationEnvelope(
            target=target,
            subject=rendered.subject or body.event,
            body_text=rendered.body_text,
            body_html=rendered.body_html,
            severity=body.severity,
            event=body.event,
            context=body.context,
            request_id=principal.request_id,
            tenant_id=principal.tenant_id,
        )
        result, attempts = await deliver(
            channel=channel, envelope=envelope, max_retries=app.state.max_retries
        )
        record = app.state.recorder.record(
            envelope=envelope, result=result, attempts=attempts, principal=principal,
        )
        deliveries.append(
            {
                "channel": ch_name,
                "ok": result.ok,
                "attempts": attempts,
                "delivery_id": record.id,
                "detail": record.detail,
            }
        )

    overall = all(d["ok"] for d in deliveries) if deliveries else False
    return {"status": "ok" if overall else "partial" if deliveries else "no_route",
            "deliveries": deliveries}


def _default_target(channel_name: str, principal: Principal) -> str:
    """Best-effort default routing target when caller doesn't specify one."""
    import os

    if channel_name == "ws":
        return f"{principal.tenant_id}:{principal.user_id}"
    if channel_name == "slack":
        return os.getenv("HAP_NOTIFY_DEFAULT_SLACK", "#hap-demo")
    if channel_name == "teams":
        return os.getenv("HAP_NOTIFY_DEFAULT_TEAMS", "")  # webhook lives in env
    if channel_name == "email":
        return os.getenv("HAP_NOTIFY_DEFAULT_EMAIL", "ops@example.com")
    return ""
