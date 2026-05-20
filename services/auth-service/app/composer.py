"""RBAC composer.

Given an SSO subject + tenant, returns the canonical `(roles[], permissions[])`
this user gets right now. The frontend / api-gateway / every microservice
agree on the same answer because they all introspect through this service.

Composition rules:
- Roles: union of role names bound to the user.
- Permissions: union of every role's `permissions` JSONB column.
- Wildcard `*` short-circuits — once any role grants `*`, the effective set
  is `{*}` and `Principal.has_permission` returns True for everything.
- Auto-includes the role `readonly` for any active user with no bindings,
  so a freshly-provisioned user can at least open the dashboard.

Tenant-scoped throughout — we filter by `tenant_id` in every query so a user
in tenant A can never inherit roles from tenant B even if a role with the
same name exists in both.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.db import Role, User, UserRole


@dataclass(slots=True)
class ComposedRBAC:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    sso_subject: str
    email: str | None
    display_name: str | None
    status: str
    roles: list[str]
    permissions: list[str]
    """Sorted, deduped. Contains '*' iff at least one role granted it."""

    role_ids: list[str]

    def has_wildcard(self) -> bool:
        return "*" in self.permissions

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": str(self.user_id),
            "tenant_id": str(self.tenant_id),
            "sso_subject": self.sso_subject,
            "email": self.email,
            "display_name": self.display_name,
            "status": self.status,
            "roles": list(self.roles),
            "permissions": list(self.permissions),
            "role_ids": list(self.role_ids),
            "active": self.status == "active",
        }


class RBACComposer:
    """Reads users + role bindings + role definitions to produce ComposedRBAC."""

    DEFAULT_FALLBACK_ROLE = "readonly"

    def __init__(self, sessionmaker: async_sessionmaker) -> None:
        self._sm = sessionmaker

    async def compose_for_user_id(self, user_id: uuid.UUID) -> ComposedRBAC | None:
        async with self._sm() as db:
            user = await db.get(User, user_id)
            if user is None:
                return None
            role_rows = await self._roles_for(db, user.id, user.tenant_id)
            return _combine(user, role_rows)

    async def compose_for_sso(
        self,
        *,
        tenant_id: uuid.UUID,
        sso_subject: str,
    ) -> ComposedRBAC | None:
        async with self._sm() as db:
            user = await db.scalar(
                select(User).where(
                    User.tenant_id == tenant_id, User.sso_subject == sso_subject,
                )
            )
            if user is None:
                return None
            role_rows = await self._roles_for(db, user.id, user.tenant_id)
            return _combine(user, role_rows)

    async def list_users(self, *, tenant_id: uuid.UUID, limit: int = 200) -> list[ComposedRBAC]:
        async with self._sm() as db:
            users = (
                await db.execute(
                    select(User).where(User.tenant_id == tenant_id)
                    .order_by(User.created_at.desc()).limit(limit)
                )
            ).scalars().all()
            out: list[ComposedRBAC] = []
            for u in users:
                role_rows = await self._roles_for(db, u.id, u.tenant_id)
                out.append(_combine(u, role_rows))
        return out

    # ── internals ──────────────────────────────────────────────────────
    async def _roles_for(self, db, user_id: uuid.UUID, tenant_id: uuid.UUID) -> list[Role]:
        stmt = (
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user_id)
            # Roles are global (tenant_id IS NULL) OR scoped to the user's tenant.
            .where((Role.tenant_id.is_(None)) | (Role.tenant_id == tenant_id))
        )
        return list((await db.execute(stmt)).scalars().all())

    async def role_by_name(self, db, tenant_id: uuid.UUID, name: str) -> Role | None:
        stmt = (
            select(Role).where(Role.name == name)
            .where((Role.tenant_id.is_(None)) | (Role.tenant_id == tenant_id))
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()


def _combine(user: User, role_rows: Iterable[Role]) -> ComposedRBAC:
    role_names: list[str] = []
    role_ids: list[str] = []
    perms: set[str] = set()
    for r in role_rows:
        role_names.append(r.name)
        role_ids.append(str(r.id))
        for p in (r.permissions or []):
            perms.add(str(p))
    if "*" in perms:
        # Collapse to wildcard so callers see the canonical short-circuit.
        perms = {"*"}
    return ComposedRBAC(
        user_id=user.id,
        tenant_id=user.tenant_id,
        sso_subject=user.sso_subject,
        email=user.email,
        display_name=user.display_name,
        status=user.status,
        roles=sorted(set(role_names)),
        permissions=sorted(perms),
        role_ids=sorted(set(role_ids)),
    )


# ─── Async-friendly fallback loader (the inline one above is sync-stub) ───
async def compose_with_fallback(
    composer: RBACComposer,
    *,
    tenant_id: uuid.UUID,
    sso_subject: str,
) -> ComposedRBAC | None:
    """Convenience: compose, and if the user has zero roles, attach the
    DEFAULT_FALLBACK_ROLE binding in-memory (no DB write) so the response
    surfaces the effective permissions.
    """
    composed = await composer.compose_for_sso(tenant_id=tenant_id, sso_subject=sso_subject)
    if composed is None:
        return None
    if composed.roles:
        return composed
    # Re-load with the fallback role attached.
    async with composer._sm() as db:  # type: ignore[attr-defined]
        fb = await composer.role_by_name(db, tenant_id, composer.DEFAULT_FALLBACK_ROLE)
    if fb is None:
        return composed
    perms = sorted({str(p) for p in (fb.permissions or [])})
    if "*" in perms:
        perms = ["*"]
    return ComposedRBAC(
        user_id=composed.user_id,
        tenant_id=composed.tenant_id,
        sso_subject=composed.sso_subject,
        email=composed.email,
        display_name=composed.display_name,
        status=composed.status,
        roles=[fb.name],
        permissions=perms,
        role_ids=[str(fb.id)],
    )


__all__ = ["ComposedRBAC", "RBACComposer", "compose_with_fallback"]
