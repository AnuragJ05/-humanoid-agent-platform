"""Tenant CRUD.

Tenants are the top-level isolation unit. Roles, users, leases, audit
events — everything is tenant-scoped. The bootstrap tenant (slug=`default`)
is created by `db/init/002_identity.sql` and is **immortal** (cannot be
deleted) so the dev environment always works.

All mutations require `tenants.manage` (or admin/`*`). Reads require
`tenants.read`.
"""

from __future__ import annotations

import re
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.db import Tenant, User
from hap_shared.errors import ConflictError, NotFoundError, ValidationError
from hap_shared.fastapi import get_principal
from hap_shared.security.principal import Principal


tenants_router = APIRouter(prefix="/tenants", tags=["tenants"])

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_IMMORTAL_SLUG = "default"


def _state():
    from app.main import app as _app

    return _app.state


def _require_tenants_read(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("tenants.read")


def _require_tenants_manage(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("tenants.manage")


class TenantIn(BaseModel):
    slug: str = Field(min_length=2, max_length=63)
    name: str = Field(min_length=1, max_length=128)
    status: str = "active"


def _view(t: Tenant, *, user_count: int | None = None) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "slug": t.slug,
        "name": t.name,
        "status": t.status,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "user_count": user_count,
        "immortal": t.slug == _IMMORTAL_SLUG,
    }


@tenants_router.get("")
async def list_tenants(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_tenants_read(principal)
    state = _state()
    sm: async_sessionmaker = state.db_session
    async with sm() as db:
        rows = (await db.execute(select(Tenant).order_by(Tenant.slug))).scalars().all()
        # Per-tenant user counts in one query.
        counts: dict[uuid.UUID, int] = {}
        for tid, n in (
            await db.execute(
                select(User.tenant_id, func.count(User.id)).group_by(User.tenant_id)
            )
        ).all():
            counts[tid] = int(n)
    return {"tenants": [_view(t, user_count=counts.get(t.id, 0)) for t in rows]}


@tenants_router.post("")
async def create_tenant(
    body: TenantIn,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_tenants_manage(principal)
    if not _SLUG_RE.match(body.slug):
        raise ValidationError("slug must be lowercase alphanumeric or hyphen, 2-63 chars")

    state = _state()
    sm: async_sessionmaker = state.db_session
    async with sm() as db:
        existing = await db.scalar(select(Tenant).where(Tenant.slug == body.slug))
        if existing is not None:
            raise ConflictError(f"tenant {body.slug!r} already exists")
        t = Tenant(slug=body.slug, name=body.name, status=body.status)
        db.add(t)
        await db.commit()
        await db.refresh(t)

    state.audit.fire_and_forget(
        principal=principal, action="tenant.created", target=str(t.id),
        payload={"slug": body.slug, "name": body.name},
    )
    return _view(t, user_count=0)


@tenants_router.delete("/{tenant_id}")
async def delete_tenant(
    tenant_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_tenants_manage(principal)
    state = _state()
    sm: async_sessionmaker = state.db_session
    try:
        tid = uuid.UUID(tenant_id)
    except (ValueError, TypeError):
        raise ValidationError("tenant_id must be a UUID")

    async with sm() as db:
        t = await db.get(Tenant, tid)
        if t is None:
            raise NotFoundError(f"tenant {tenant_id} not found")
        if t.slug == _IMMORTAL_SLUG:
            raise ValidationError("the 'default' tenant cannot be deleted")
        slug = t.slug
        await db.delete(t)
        await db.commit()

    # Cache + ledger + denylist all carry tenant ids; flush them so we
    # don't leak stale grants from the deleted tenant.
    await state.cache.invalidate_tenant(tenant_id=str(tid))

    state.audit.fire_and_forget(
        principal=principal, action="tenant.deleted", target=tenant_id,
        payload={"slug": slug},
    )
    return {"deleted": tenant_id, "slug": slug}


__all__ = ["tenants_router"]
