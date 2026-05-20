"""Security Service — classify actions, run the approval queue, sign tickets."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from hap_shared.config import get_settings
from hap_shared.db.session import get_engine, get_sessionmaker
from hap_shared.errors import ApprovalRequiredError
from hap_shared.fastapi import create_app, get_principal
from hap_shared.realtime import RealtimeBus
from hap_shared.security.principal import Principal

from app.application.approvals import ApprovalQueue
from app.domain.classifier import classify_action
from app.domain.policy import evaluate as policy_evaluate
from app.domain.tickets import TicketIssuer
from app.domain.vault_signer import select_signer


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    engine = get_engine()
    sm = get_sessionmaker(engine)
    bus = RealtimeBus()
    signer, signer_mode = select_signer(secret=s.internal_jwt_secret)
    issuer = TicketIssuer(signer, ttl_seconds=300)
    app.state.db_engine = engine
    app.state.db_session = sm
    app.state.bus = bus
    app.state.issuer = issuer
    app.state.signer_mode = signer_mode
    app.state.queue = ApprovalQueue(sessionmaker=sm, bus=bus, issuer=issuer)
    try:
        yield
    finally:
        await bus.aclose()
        await engine.dispose()


app = create_app(
    service_name="security-service",
    version="0.1.0",
    description="Risk classification, approval queue, ticket issuance.",
    extra_lifespan=_lifespan,
)


# ─── Classify ──────────────────────────────────────────────────────────────
class ClassifyRequest(BaseModel):
    capability: str
    args: dict[str, Any] = Field(default_factory=dict)
    target_env: str = "dev"
    blast_radius: int = 1
    raw_command: str | None = None


class ClassifyResponse(BaseModel):
    level: str
    score: int
    reasons: list[str]
    reversibility: str
    blast_radius: int
    target_env: str
    dry_run_supported: bool
    requires_two_person: bool
    auto_approve: bool


def _assess(body: ClassifyRequest, principal: Principal | None = None) -> dict[str, Any]:
    s = get_settings()
    a = classify_action(
        capability=body.capability,
        args=body.args,
        target_env=body.target_env,
        blast_radius=body.blast_radius,
        raw_command=body.raw_command,
    )
    d = a.as_dict()
    d["auto_approve"] = a.score < s.risk_threshold_auto and a.level == "safe"

    # Layer the OPA-style policy decision on top of risk scoring.
    decision = policy_evaluate(
        user={
            "roles": list(principal.roles) if principal else [],
            "permissions": list(principal.permissions) if principal else [],
        },
        action=body.capability,
        resource={
            "env": body.target_env,
            "blast_radius": body.blast_radius,
            "reversibility": a.reversibility,
        },
    )
    d["policy"] = {
        "allow": decision.allow,
        "require_two_person": decision.require_two_person,
        "reasons": decision.reasons,
    }
    # Policy can escalate (but never relax) the two-person requirement.
    if decision.require_two_person:
        d["requires_two_person"] = True
    return d


@app.post("/classify")
async def classify(
    body: ClassifyRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    return _assess(body, principal)


# ─── Issue ticket directly (admin / agent shortcut for safe-but-tracked) ───
class IssueTicketRequest(BaseModel):
    task_step_id: str
    capability: str
    args: dict[str, Any]
    approver_ids: list[str]


@app.post("/tickets")
async def issue_ticket(
    body: IssueTicketRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    principal.require_permission("approval:execute")
    issuer: TicketIssuer = app.state.issuer
    if principal.user_id not in body.approver_ids:
        body.approver_ids = [*body.approver_ids, principal.user_id]
    ticket = issuer.issue(
        task_step_id=body.task_step_id,
        capability=body.capability,
        args=body.args,
        approver_ids=body.approver_ids,
    )
    return {
        "ticket_id": ticket.ticket_id,
        "task_step_id": ticket.task_step_id,
        "capability": ticket.capability,
        "args_hash": ticket.args_hash,
        "approvers": ticket.approvers,
        "signatures": ticket.signatures,
        "issued_at": ticket.issued_at,
        "expires_at": ticket.expires_at,
        "nonce": ticket.nonce,
    }


@app.get("/public-key")
async def public_key() -> dict[str, str]:
    issuer: TicketIssuer = app.state.issuer
    return {
        "public_key_hex": issuer.public_key.encode().hex(),
        "signer_mode": getattr(app.state, "signer_mode", "local-derived"),
    }


# ── Phase 15: Vault lease revocation ──────────────────────────────────────
class _VaultRevokeBody(BaseModel):
    actor: str | None = None
    reason: str | None = None
    prefix: str = "auth/"
    """Vault path prefix to revoke. `auth/` revokes every auth-method lease;
    pass `database/creds/` to revoke just dynamic DB creds, etc."""


@app.post("/admin/vault/revoke_all")
async def admin_vault_revoke_all(
    body: _VaultRevokeBody,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Revoke every Vault lease under `prefix`. Best-effort.

    Honors the existing `HAP_USE_VAULT_TRANSIT` feature flag — if Vault is
    disabled or unreachable we return a structured "skipped" response so the
    incident command UI can surface that fact without the kill switch
    failing as a whole.
    """
    if "*" not in principal.permissions and "admin" not in principal.roles:
        principal.require_permission("admin:kill_switch")

    import os
    import httpx

    use_vault = os.getenv("HAP_USE_VAULT_TRANSIT", "auto").lower()
    addr = os.getenv("VAULT_ADDR")
    token = os.getenv("VAULT_TOKEN")

    if use_vault in {"0", "false", "no"} or not (addr and token):
        return {
            "ok": True,
            "skipped": True,
            "reason": "vault not configured",
            "actor": body.actor or principal.user_id,
        }

    prefix = body.prefix.strip("/").lstrip("/") + "/"
    url = f"{addr.rstrip('/')}/v1/sys/leases/revoke-prefix/{prefix}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(url, headers={"X-Vault-Token": token})
        return {
            "ok": r.status_code in {200, 204},
            "status_code": r.status_code,
            "prefix": body.prefix,
            "actor": body.actor or principal.user_id,
            "reason": body.reason,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc)[:200],
            "prefix": body.prefix,
            "actor": body.actor or principal.user_id,
        }


# ─── Approval queue ────────────────────────────────────────────────────────
class ApprovalRequest(BaseModel):
    step_id: str
    capability: str
    args: dict[str, Any]
    assessment: dict[str, Any]
    diff_preview: dict[str, Any] | None = None
    blast_radius: dict[str, Any] | None = None


class DecideRequest(BaseModel):
    decision: str = Field(pattern=r"^(approved|rejected)$")
    capability: str
    args: dict[str, Any]


def _approval_view(ap) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {
        "id": str(ap.id),
        "step_id": str(ap.step_id),
        "requested_by": str(ap.requested_by),
        "requested_at": ap.requested_at.isoformat() if ap.requested_at else None,
        "decision": ap.decision,
        "decided_by": str(ap.decided_by) if ap.decided_by else None,
        "decided_at": ap.decided_at.isoformat() if ap.decided_at else None,
        "diff_preview": ap.diff_preview,
        "blast_radius": ap.blast_radius,
        "expires_at": ap.expires_at.isoformat() if ap.expires_at else None,
        "two_person": ap.two_person,
        "cosignatures": ap.cosignatures or [],
    }


@app.post("/approvals")
async def request_approval(
    body: ApprovalRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    queue: ApprovalQueue = app.state.queue
    ap = await queue.request(
        principal=principal,
        step_id=uuid.UUID(body.step_id),
        capability=body.capability,
        args=body.args,
        assessment=body.assessment,
        diff_preview=body.diff_preview,
        blast_radius=body.blast_radius,
    )
    return _approval_view(ap)


@app.get("/approvals")
async def list_approvals(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    queue: ApprovalQueue = app.state.queue
    rows = await queue.list_pending(principal=principal)
    return {"approvals": [_approval_view(r) for r in rows]}


@app.get("/approvals/{approval_id}")
async def get_approval(
    approval_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    queue: ApprovalQueue = app.state.queue
    ap = await queue.get(approval_id=uuid.UUID(approval_id))
    return _approval_view(ap)


@app.post("/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: str,
    body: DecideRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    principal.require_permission("approval:execute")
    queue: ApprovalQueue = app.state.queue
    ap, ticket = await queue.decide(
        principal=principal,
        approval_id=uuid.UUID(approval_id),
        decision=body.decision,
        capability=body.capability,
        args=body.args,
    )
    out = _approval_view(ap)
    if ticket is not None:
        out["ticket"] = {
            "ticket_id": ticket.ticket_id,
            "task_step_id": ticket.task_step_id,
            "capability": ticket.capability,
            "args_hash": ticket.args_hash,
            "approvers": ticket.approvers,
            "signatures": ticket.signatures,
            "issued_at": ticket.issued_at,
            "expires_at": ticket.expires_at,
            "nonce": ticket.nonce,
        }
    return out


# ─── Convenience: classify-and-throw helper ────────────────────────────────
@app.post("/enforce")
async def enforce(
    body: ClassifyRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    a = _assess(body, principal)
    if not a["auto_approve"]:
        raise ApprovalRequiredError("Action requires approval", details=a)
    return {"approved": True, "assessment": a}
