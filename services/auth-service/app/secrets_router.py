"""HTTP surface for Vault dynamic secrets.

Endpoints:
    GET    /secrets/backends                — declared backends + per-role required perm
    POST   /secrets/lease                    — issue a lease, persist it in the ledger
    GET    /secrets/leases                   — list my leases (admin: all in tenant, ?all=1)
    GET    /secrets/leases/{lease_id}        — fetch a single lease record
    DELETE /secrets/leases/{lease_id}        — revoke (Vault + ledger)
"""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from hap_shared.db import IdentityResolver
from hap_shared.errors import NotFoundError, ValidationError
from hap_shared.fastapi import get_principal
from hap_shared.security.principal import Principal

from app.lease_ledger import LeaseRecord
from app.secrets import declared_backends


secrets_router = APIRouter(prefix="/secrets", tags=["secrets"])


def _state():
    from app.main import app as _app

    return _app.state


def _require_secrets_read(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("secrets.read")


def _require_secrets_write(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("secrets.write")


# ── Schemas ───────────────────────────────────────────────────────────────
class IssueLeaseRequest(BaseModel):
    family: str = Field(pattern=r"^(db|aws|kv)$")
    role: str = Field(min_length=1, max_length=128)
    ttl_seconds: int | None = Field(default=None, ge=60, le=86_400)


# ── Routes ────────────────────────────────────────────────────────────────
@secrets_router.get("/backends")
async def list_backends(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_secrets_read(principal)
    return {
        "backends": [
            {"family": b.family, "role": b.role, "description": b.description,
             "requires_perm": b.requires_perm}
            for b in declared_backends()
        ]
    }


@secrets_router.post("/lease")
async def issue_lease(
    body: IssueLeaseRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Issue a lease against the declared role. The required permission is
    determined by the backend's `requires_perm` so a `db.app-readwrite`
    issuance can be gated separately from `db.app-readonly`."""
    state = _state()
    backends = {(b.family, b.role): b for b in declared_backends()}
    decl = backends.get((body.family, body.role))

    # If the backend isn't declared, treat the request as a write-level op
    # — operators must opt in by listing the backend in HAP_VAULT_BACKENDS_JSON.
    required_perm = decl.requires_perm if decl else "secrets.write"
    if "*" in principal.permissions or "admin" in principal.roles:
        pass
    else:
        principal.require_permission(required_perm)

    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    issued = await state.secrets.issue(
        family=body.family, role=body.role, ttl_seconds=body.ttl_seconds,
    )
    rec = LeaseRecord(
        lease_id=issued.lease_id,
        backend=issued.backend,
        role=issued.role,
        tenant_id=str(tenant_uuid),
        actor_user_id=principal.user_id,
        ttl_seconds=issued.ttl_seconds,
        issued_at=issued.issued_at,
        expires_at=issued.expires_at(),
        live=issued.live,
    )
    await state.lease_ledger.add(rec)

    state.audit.fire_and_forget(
        principal=principal, action="secrets.lease_issued", target=issued.lease_id,
        payload={"backend": body.family, "role": body.role, "live": issued.live,
                 "ttl_seconds": issued.ttl_seconds},
    )
    return {**rec.as_dict(), "data": issued.data}


@secrets_router.get("/leases")
async def list_leases(
    principal: Annotated[Principal, Depends(get_principal)],
    all: bool = False,
    include_expired: bool = False,
) -> dict[str, Any]:
    _require_secrets_read(principal)
    state = _state()
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    if all:
        # admin view — everyone in this tenant
        if "*" not in principal.permissions and "admin" not in principal.roles:
            principal.require_permission("secrets.write")
        rows = await state.lease_ledger.list_for_tenant(
            tenant_id=str(tenant_uuid), include_expired=include_expired,
        )
    else:
        rows = await state.lease_ledger.list_for_tenant(
            tenant_id=str(tenant_uuid),
            actor_user_id=principal.user_id,
            include_expired=include_expired,
        )
    return {"leases": [r.as_dict() for r in rows], "now": time.time(),
            "ledger_backend": state.lease_ledger.backend_name}


@secrets_router.get("/leases/{lease_id}")
async def get_lease(
    lease_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_secrets_read(principal)
    state = _state()
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)
    rec = await state.lease_ledger.get(tenant_id=str(tenant_uuid), lease_id=lease_id)
    if rec is None:
        raise NotFoundError(f"lease {lease_id} not found")
    if rec.actor_user_id != principal.user_id and (
        "*" not in principal.permissions and "admin" not in principal.roles
    ):
        principal.require_permission("secrets.write")
    return rec.as_dict()


@secrets_router.delete("/leases/{lease_id}")
async def revoke_lease(
    lease_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    state = _state()
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)
    rec = await state.lease_ledger.get(tenant_id=str(tenant_uuid), lease_id=lease_id)
    if rec is None:
        raise NotFoundError(f"lease {lease_id} not found")
    if rec.actor_user_id != principal.user_id and (
        "*" not in principal.permissions and "admin" not in principal.roles
    ):
        principal.require_permission("secrets.write")

    if rec.live:
        ok = await state.secrets.revoke(lease_id)
        if not ok:
            # We still drop from the ledger so the UI doesn't show a phantom.
            pass

    await state.lease_ledger.remove(tenant_id=str(tenant_uuid), lease_id=lease_id)
    state.audit.fire_and_forget(
        principal=principal, action="secrets.lease_revoked", target=lease_id,
        payload={"backend": rec.backend, "role": rec.role, "live": rec.live},
    )
    return {"revoked": lease_id}


__all__ = ["secrets_router"]
