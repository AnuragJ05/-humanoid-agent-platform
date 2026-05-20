"""Live RBAC admin endpoints — read & write the `hap.roles` table.

Mutations require `admin:roles.manage`; reads require `admin:roles.read`.
Built-in roles can have permissions edited but cannot be renamed or deleted.
Every change fires an audit event AND invalidates the per-user permission
cache so the next /introspect read picks up the new effective permissions.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.db import Role
from hap_shared.errors import NotFoundError, ValidationError
from hap_shared.fastapi import get_principal
from hap_shared.security.principal import Principal

rbac_router = APIRouter(prefix="/rbac", tags=["rbac"])


def _get_state():
    from app.main import app as _app

    return _app.state


def _require_roles_read(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("admin:roles.read")


def _require_roles_manage(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("admin:roles.manage")


class RoleIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = None
    permissions: list[str] = Field(default_factory=list)


def _view(r: Role) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "tenant_id": str(r.tenant_id) if r.tenant_id else None,
        "name": r.name,
        "description": r.description,
        "permissions": r.permissions,
        "is_builtin": r.is_builtin,
    }


@rbac_router.get("/roles")
async def list_roles(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_roles_read(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    async with sm() as db:
        rows = (
            await db.execute(select(Role).order_by(Role.is_builtin.desc(), Role.name))
        ).scalars().all()
    return {"roles": [_view(r) for r in rows]}


@rbac_router.post("/roles")
async def create_role(
    body: RoleIn,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_roles_manage(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    async with sm() as db:
        existing = await db.scalar(select(Role).where(Role.name == body.name))
        if existing:
            raise ValidationError(f"role {body.name} already exists")
        r = Role(
            name=body.name,
            description=body.description,
            permissions=body.permissions,
            is_builtin=False,
        )
        db.add(r)
        await db.commit()
        await db.refresh(r)
    state.audit.fire_and_forget(
        principal=principal, action="role.created", target=str(r.id),
        payload={"name": r.name, "permissions": r.permissions},
    )
    # New role doesn't affect existing bindings; nothing to invalidate.
    return _view(r)


@rbac_router.put("/roles/{role_id}")
async def update_role(
    role_id: str,
    body: RoleIn,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_roles_manage(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    async with sm() as db:
        r = await db.get(Role, uuid.UUID(role_id))
        if not r:
            raise NotFoundError(f"role {role_id} not found")
        before_perms = list(r.permissions or [])
        if not r.is_builtin:
            r.name = body.name
        r.description = body.description
        r.permissions = body.permissions
        await db.commit()
        await db.refresh(r)

    state.audit.fire_and_forget(
        principal=principal, action="role.updated", target=str(r.id),
        payload={"name": r.name, "before": before_perms, "after": r.permissions},
    )
    # Permissions changed — every user bound to this role gets a fresh
    # introspect on next call. Cheapest correct invalidation is per-tenant
    # because we don't track bindings here. Operators can scale to
    # invalidate_user() if they want surgical control later.
    await state.cache.invalidate_tenant(tenant_id=str(r.tenant_id) if r.tenant_id else "")
    if not r.tenant_id:
        # Global role — bust everyone.
        await state.cache.invalidate_all()
    return _view(r)


@rbac_router.delete("/roles/{role_id}")
async def delete_role(
    role_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_roles_manage(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    async with sm() as db:
        r = await db.get(Role, uuid.UUID(role_id))
        if not r:
            raise NotFoundError(f"role {role_id} not found")
        if r.is_builtin:
            raise ValidationError("cannot delete a built-in role; clear its permissions instead")
        was_global = r.tenant_id is None
        scope_tenant = str(r.tenant_id) if r.tenant_id else ""
        await db.delete(r)
        await db.commit()
    state.audit.fire_and_forget(
        principal=principal, action="role.deleted", target=role_id, payload={},
    )
    if was_global:
        await state.cache.invalidate_all()
    else:
        await state.cache.invalidate_tenant(tenant_id=scope_tenant)
    return {"deleted": role_id}
