"""User CRUD + role-binding endpoints.

All routes are tenant-scoped via `principal.tenant_id`. Mutations require
`admin:users.manage`; reads require `admin:users.read`. The built-in `admin`
role still has `*` so admins always satisfy these.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.db import IdentityResolver, Role, User, UserRole
from hap_shared.errors import ConflictError, NotFoundError, ValidationError
from hap_shared.fastapi import get_principal
from hap_shared.security.principal import Principal

users_router = APIRouter(prefix="/users", tags=["users"])


class UserCreate(BaseModel):
    sso_subject: str = Field(min_length=1, max_length=128)
    email: str = Field(min_length=3, max_length=256)
    display_name: str | None = None
    status: str = "active"
    roles: list[str] = Field(default_factory=list)
    """Role names to bind on creation (in addition to the auto-attached default)."""


class JITRequest(BaseModel):
    """Just-in-time user provisioning from Keycloak claims.

    Idempotent: an existing user with the same `(tenant_id, sso_subject)` is
    returned with refreshed display_name/email but no role re-binding.
    """

    sso_subject: str
    email: str | None = None
    display_name: str | None = None
    default_roles: list[str] = Field(default_factory=lambda: ["readonly"])


def _user_view(u: User) -> dict[str, Any]:
    return {
        "id": str(u.id),
        "tenant_id": str(u.tenant_id),
        "sso_subject": u.sso_subject,
        "email": u.email,
        "display_name": u.display_name,
        "status": u.status,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


# ── helpers wired from main.py ────────────────────────────────────────────
def _get_state():
    from app.main import app as _app

    return _app.state


def _require_users_read(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("admin:users.read")


def _require_users_manage(p: Principal) -> None:
    if "*" in p.permissions or "admin" in p.roles:
        return
    p.require_permission("admin:users.manage")


# ── List + read ──────────────────────────────────────────────────────────
@users_router.get("")
async def list_users(
    principal: Annotated[Principal, Depends(get_principal)],
    limit: int = 200,
) -> dict[str, Any]:
    _require_users_read(principal)
    state = _get_state()
    composer = state.composer
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)
    rows = await composer.list_users(tenant_id=tenant_uuid, limit=max(1, min(limit, 1000)))
    return {"users": [r.as_dict() for r in rows]}


@users_router.get("/{user_id}")
async def get_user(
    user_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_users_read(principal)
    composer = _get_state().composer
    composed = await composer.compose_for_user_id(uuid.UUID(user_id))
    if composed is None:
        raise NotFoundError(f"user {user_id} not found")
    if str(composed.tenant_id) != _tenant_uuid_str(principal):
        raise NotFoundError(f"user {user_id} not found")
    return composed.as_dict()


def _tenant_uuid_str(p: Principal) -> str:
    """Best-effort tenant string match for view-side filtering.

    The composer already returns a UUID; the principal's tenant might be a
    slug. Lazily resolved when the slug-vs-UUID check matters.
    """
    return p.tenant_id  # caller compares with str(composed.tenant_id) only when both are UUIDs


# ── Create / JIT ─────────────────────────────────────────────────────────
@users_router.post("")
async def create_user(
    body: UserCreate,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_users_manage(principal)
    state = _get_state()
    composer = state.composer
    identity: IdentityResolver = state.identity
    sm: async_sessionmaker = state.db_session
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    async with sm() as db:
        existing = await db.scalar(
            select(User).where(
                User.tenant_id == tenant_uuid, User.sso_subject == body.sso_subject,
            )
        )
        if existing is not None:
            raise ConflictError(f"user {body.sso_subject} already exists")
        u = User(
            tenant_id=tenant_uuid,
            sso_subject=body.sso_subject,
            email=body.email,
            display_name=body.display_name or body.sso_subject,
            status=body.status,
        )
        db.add(u)
        await db.commit()
        await db.refresh(u)

        for role_name in body.roles:
            role = await composer.role_by_name(db, tenant_uuid, role_name)
            if role is None:
                continue
            db.add(UserRole(user_id=u.id, role_id=role.id))
        if body.roles:
            await db.commit()

    state.audit.fire_and_forget(
        principal=principal, action="user.created", target=str(u.id),
        payload={"sso_subject": body.sso_subject, "email": body.email, "roles": body.roles},
    )
    composed = await composer.compose_for_user_id(u.id)
    assert composed is not None
    await state.cache.invalidate_user(tenant_id=str(tenant_uuid), user_id=str(u.id))
    return composed.as_dict()


@users_router.post("/jit")
async def jit_user(
    body: JITRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Just-in-time provisioning. Safe to call on every login."""
    _require_users_manage(principal)
    state = _get_state()
    composer = state.composer
    identity: IdentityResolver = state.identity
    sm: async_sessionmaker = state.db_session
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    async with sm() as db:
        u = await db.scalar(
            select(User).where(
                User.tenant_id == tenant_uuid, User.sso_subject == body.sso_subject,
            )
        )
        if u is None:
            u = User(
                tenant_id=tenant_uuid,
                sso_subject=body.sso_subject,
                email=body.email or f"{body.sso_subject}@local",
                display_name=body.display_name or body.sso_subject,
                status="active",
            )
            db.add(u)
            await db.flush()
            for role_name in body.default_roles:
                role = await composer.role_by_name(db, tenant_uuid, role_name)
                if role is None:
                    continue
                db.add(UserRole(user_id=u.id, role_id=role.id))
            await db.commit()
            state.audit.fire_and_forget(
                principal=principal, action="user.jit_provisioned", target=str(u.id),
                payload={"sso_subject": body.sso_subject, "default_roles": body.default_roles},
            )
        else:
            # Refresh display fields if the IdP changed them.
            dirty = False
            if body.email and body.email != u.email:
                u.email = body.email
                dirty = True
            if body.display_name and body.display_name != u.display_name:
                u.display_name = body.display_name
                dirty = True
            if dirty:
                await db.commit()
                state.audit.fire_and_forget(
                    principal=principal, action="user.refreshed", target=str(u.id),
                    payload={"email": body.email, "display_name": body.display_name},
                )

    composed = await composer.compose_for_user_id(u.id)
    assert composed is not None
    await state.cache.invalidate_user(tenant_id=str(tenant_uuid), user_id=str(u.id))
    return composed.as_dict()


# ── Delete ────────────────────────────────────────────────────────────────
@users_router.delete("/{user_id}")
async def delete_user(
    user_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_users_manage(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    async with sm() as db:
        u = await db.get(User, uuid.UUID(user_id))
        if u is None or u.tenant_id != tenant_uuid:
            raise NotFoundError(f"user {user_id} not found")
        await db.delete(u)
        await db.commit()

    state.audit.fire_and_forget(
        principal=principal, action="user.deleted", target=user_id, payload={},
    )
    await state.cache.invalidate_user(tenant_id=str(tenant_uuid), user_id=user_id)
    # Phase 4 deepening: kill any outstanding bearer tokens for this user so a
    # fired employee can't keep using a recently-issued JWT until expiry.
    denylist = getattr(state, "denylist", None)
    if denylist is not None:
        await denylist.revoke_user(user_id)
    return {"deleted": user_id}


class _StatusBody(BaseModel):
    status: str = Field(pattern=r"^(active|disabled|suspended)$")


@users_router.post("/{user_id}/status")
async def set_user_status(
    user_id: str,
    body: _StatusBody,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Enable / disable a user. Disabling auto-revokes their tokens."""
    _require_users_manage(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    async with sm() as db:
        u = await db.get(User, uuid.UUID(user_id))
        if u is None or u.tenant_id != tenant_uuid:
            raise NotFoundError(f"user {user_id} not found")
        previous = u.status
        u.status = body.status
        await db.commit()

    state.audit.fire_and_forget(
        principal=principal, action="user.status_changed", target=user_id,
        payload={"from": previous, "to": body.status},
    )
    await state.cache.invalidate_user(tenant_id=str(tenant_uuid), user_id=user_id)
    if body.status != "active":
        denylist = getattr(state, "denylist", None)
        if denylist is not None:
            await denylist.revoke_user(user_id)

    composed = await state.composer.compose_for_user_id(uuid.UUID(user_id))
    return composed.as_dict() if composed else {"ok": True, "status": body.status}


# ── Role bindings ─────────────────────────────────────────────────────────
@users_router.post("/{user_id}/roles/{role_id}")
async def bind_role(
    user_id: str,
    role_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_users_manage(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    user_uid = uuid.UUID(user_id)
    role_uid = uuid.UUID(role_id)

    async with sm() as db:
        u = await db.get(User, user_uid)
        if u is None or u.tenant_id != tenant_uuid:
            raise NotFoundError(f"user {user_id} not found")
        role = await db.get(Role, role_uid)
        if role is None:
            raise NotFoundError(f"role {role_id} not found")
        if role.tenant_id is not None and role.tenant_id != tenant_uuid:
            raise ValidationError("role belongs to another tenant")
        existing = await db.get(UserRole, {"user_id": user_uid, "role_id": role_uid})
        if existing is None:
            db.add(UserRole(user_id=user_uid, role_id=role_uid))
            await db.commit()

    state.audit.fire_and_forget(
        principal=principal, action="user.role.bound", target=user_id,
        payload={"role_id": role_id, "role_name": role.name},
    )
    await state.cache.invalidate_user(tenant_id=str(tenant_uuid), user_id=user_id)
    composed = await state.composer.compose_for_user_id(user_uid)
    return composed.as_dict() if composed else {"ok": True}


@users_router.delete("/{user_id}/roles/{role_id}")
async def unbind_role(
    user_id: str,
    role_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    _require_users_manage(principal)
    state = _get_state()
    sm: async_sessionmaker = state.db_session
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    user_uid = uuid.UUID(user_id)
    role_uid = uuid.UUID(role_id)

    async with sm() as db:
        u = await db.get(User, user_uid)
        if u is None or u.tenant_id != tenant_uuid:
            raise NotFoundError(f"user {user_id} not found")
        binding = await db.get(UserRole, {"user_id": user_uid, "role_id": role_uid})
        if binding is None:
            return {"ok": True, "noop": True}
        await db.delete(binding)
        await db.commit()

    state.audit.fire_and_forget(
        principal=principal, action="user.role.unbound", target=user_id,
        payload={"role_id": role_id},
    )
    await state.cache.invalidate_user(tenant_id=str(tenant_uuid), user_id=user_id)
    composed = await state.composer.compose_for_user_id(user_uid)
    return composed.as_dict() if composed else {"ok": True}


__all__ = ["users_router"]
