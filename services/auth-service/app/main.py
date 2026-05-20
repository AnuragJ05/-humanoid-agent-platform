"""Auth Service — user/role admin, RBAC composition, permission cache.

The browser does its OIDC dance with Keycloak directly; the api-gateway
validates the resulting JWT. This service:

- Owns the canonical user + role-binding state in Postgres.
- Composes `(roles, permissions)` for any user via `RBACComposer`.
- Caches the composed view per `(tenant, user)` in Redis (or in-memory).
- JIT-provisions users from Keycloak claims.
- Serves /me, /introspect, RBAC admin, user CRUD + role bindings.
- Audits every mutation into the hash-chained audit log.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from hap_shared.db import IdentityResolver
from hap_shared.db.session import get_engine, get_sessionmaker
from hap_shared.errors import NotFoundError
from hap_shared.fastapi import create_app, get_principal
from hap_shared.security.principal import Principal

from app.audit import AuditHook
from app.cache import build_default_cache, cache_ttl_seconds
from app.composer import RBACComposer, compose_with_fallback
from app.denylist import build_default_denylist
from app.lease_ledger import build_default_ledger
from app.rbac_admin import rbac_router
from app.secrets import VaultSecretsManager
from app.secrets_router import secrets_router
from app.tenants_router import tenants_router
from app.users import users_router


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = get_engine()
    sm = get_sessionmaker(engine)
    app.state.db_engine = engine
    app.state.db_session = sm
    app.state.identity = IdentityResolver(sm)
    app.state.composer = RBACComposer(sm)
    app.state.cache = build_default_cache()
    app.state.audit = AuditHook()
    app.state.denylist = build_default_denylist()
    app.state.lease_ledger = build_default_ledger()
    app.state.secrets = VaultSecretsManager()
    try:
        yield
    finally:
        await app.state.secrets.aclose()
        await app.state.audit.aclose()
        await engine.dispose()


app = create_app(
    service_name="auth-service",
    version="0.3.0",
    description="HAP authentication, identity, RBAC, secrets, tenants.",
    extra_lifespan=_lifespan,
)
app.include_router(rbac_router)
app.include_router(users_router)
app.include_router(secrets_router)
app.include_router(tenants_router)


class IntrospectResponse(BaseModel):
    user_id: str
    tenant_id: str
    sso_subject: str | None = None
    email: str | None = None
    display_name: str | None = None
    roles: list[str]
    permissions: list[str]
    role_ids: list[str] = []
    active: bool = True
    cache: str = "miss"


@app.get("/me", response_model=IntrospectResponse)
async def me(
    principal: Annotated[Principal, Depends(get_principal)],
) -> IntrospectResponse:
    """Compose the caller's RBAC view, hitting the cache when warm.

    Uses `compose_with_fallback` so a freshly-provisioned user with zero
    bindings still sees the readonly perms.
    """
    state = app.state
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    # Cache lookup (string keys to keep this serialiser-free).
    cached = await state.cache.get(tenant_id=str(tenant_uuid), user_id=principal.user_id)
    if cached is not None:
        return IntrospectResponse(**{**cached, "cache": "hit"})

    composed = await compose_with_fallback(
        state.composer, tenant_id=tenant_uuid, sso_subject=principal.user_id,
    )
    if composed is None:
        # Caller exists per JWT but has no DB row yet — return what we have
        # from the JWT-derived principal instead of erroring out.
        return IntrospectResponse(
            user_id=principal.user_id,
            tenant_id=str(tenant_uuid),
            sso_subject=principal.user_id,
            email=principal.email,
            display_name=principal.display_name,
            roles=list(principal.roles),
            permissions=sorted(principal.permissions),
            cache="miss",
        )

    payload = composed.as_dict()
    await state.cache.put(
        tenant_id=str(tenant_uuid),
        user_id=str(composed.user_id),
        payload=payload,
        ttl_seconds=cache_ttl_seconds(),
    )
    return IntrospectResponse(**{**payload, "user_id": str(composed.user_id), "cache": "miss"})


@app.get("/introspect/{user_id}", response_model=IntrospectResponse)
async def introspect(
    user_id: str,
    principal: Annotated[Principal, Depends(get_principal)],
) -> IntrospectResponse:
    """Compose any user's RBAC view (admin only)."""
    if "*" not in principal.permissions and "admin" not in principal.roles:
        principal.require_permission("admin:users.read")

    state = app.state
    identity: IdentityResolver = state.identity
    tenant_uuid = await identity.tenant_uuid(principal.tenant_id)

    # Try cache.
    cached = await state.cache.get(tenant_id=str(tenant_uuid), user_id=user_id)
    if cached is not None:
        return IntrospectResponse(**{**cached, "cache": "hit"})

    import uuid as _uuid

    composed = None
    try:
        composed = await state.composer.compose_for_user_id(_uuid.UUID(user_id))
    except (ValueError, TypeError):
        # Treat as sso_subject when the path segment isn't a UUID.
        composed = await state.composer.compose_for_sso(
            tenant_id=tenant_uuid, sso_subject=user_id,
        )

    if composed is None:
        raise NotFoundError(f"user {user_id} not found")
    if str(composed.tenant_id) != str(tenant_uuid):
        raise NotFoundError(f"user {user_id} not found")

    payload = composed.as_dict()
    await state.cache.put(
        tenant_id=str(tenant_uuid),
        user_id=str(composed.user_id),
        payload=payload,
        ttl_seconds=cache_ttl_seconds(),
    )
    return IntrospectResponse(**{**payload, "user_id": str(composed.user_id), "cache": "miss"})


@app.get("/cache/stats")
async def cache_stats(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    if "*" not in principal.permissions and "admin" not in principal.roles:
        principal.require_permission("admin:users.read")
    return await app.state.cache.stats_dict()


@app.post("/cache/clear")
async def cache_clear(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    if "*" not in principal.permissions and "admin" not in principal.roles:
        principal.require_permission("admin:users.manage")
    n = await app.state.cache.invalidate_all()
    return {"cleared": n}


# ── Token denylist admin ──────────────────────────────────────────────────
class _RevokeRequest(BaseModel):
    user_id: str | None = None
    jti: str | None = None
    ttl_seconds: int | None = None


@app.post("/admin/tokens/revoke")
async def admin_revoke_token(
    body: _RevokeRequest,
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    """Revoke by user (kills every token for them) or by JTI (one specific token).

    Required permission: `admin:tokens.revoke` (admins satisfy via `*`).
    The default TTL is 24h — we never have to track every issued token,
    only the ones we want gone before their natural expiry.
    """
    if "*" not in principal.permissions and "admin" not in principal.roles:
        principal.require_permission("admin:tokens.revoke")
    if not body.user_id and not body.jti:
        return {"error": "must provide user_id or jti"}
    state = app.state
    if body.user_id:
        await state.denylist.revoke_user(body.user_id, ttl_seconds=body.ttl_seconds)
        # Also bust the per-user permission cache so any cached snapshot
        # vanishes immediately — nothing about /me will be served stale.
        identity: IdentityResolver = state.identity
        try:
            tenant_uuid = await identity.tenant_uuid(principal.tenant_id)
            await state.cache.invalidate_user(
                tenant_id=str(tenant_uuid), user_id=body.user_id,
            )
        except Exception:
            pass
        state.audit.fire_and_forget(
            principal=principal, action="tokens.revoke_user", target=body.user_id,
            payload={"ttl_seconds": body.ttl_seconds},
        )
    if body.jti:
        await state.denylist.revoke_jti(body.jti, ttl_seconds=body.ttl_seconds)
        state.audit.fire_and_forget(
            principal=principal, action="tokens.revoke_jti", target=body.jti,
            payload={"ttl_seconds": body.ttl_seconds},
        )
    return {"ok": True, "user_id": body.user_id, "jti": body.jti}


@app.get("/admin/tokens/denylist")
async def admin_list_denylist(
    principal: Annotated[Principal, Depends(get_principal)],
) -> dict[str, Any]:
    if "*" not in principal.permissions and "admin" not in principal.roles:
        principal.require_permission("admin:tokens.revoke")
    return {
        "entries": await app.state.denylist.list(),
        "stats": await app.state.denylist.stats_dict(),
    }


@app.get("/check_revoked")
async def check_revoked(
    user_id: str | None = None,
    jti: str | None = None,
) -> dict[str, Any]:
    """Public-ish endpoint for the api-gateway to consult on every request.

    Anonymous because the gateway calls it before it has resolved a Principal.
    Returns just `{revoked: bool}` so leakage is minimal.
    """
    revoked = await app.state.denylist.is_revoked(user_id=user_id, jti=jti)
    return {"revoked": revoked}
