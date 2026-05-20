"""User authentication: validates Keycloak access tokens via JWKS, then mints
an internal token for downstream services.

For dev ergonomics, when ``HAP_ENV=dev`` and the bearer token starts with
``dev.``, we accept a pre-shared dev-token format ``dev.<userId>.<role>``.
This shortcut is *only* honored in non-prod env.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Annotated

import httpx
import jwt
from fastapi import Depends, Header
from jwt import PyJWKClient

from hap_shared.config import BaseServiceSettings, get_settings
from hap_shared.errors import AuthenticationError
from hap_shared.security.principal import Principal


@dataclass
class _JWKSCache:
    client: PyJWKClient | None = None
    fetched_at: float = 0.0
    ttl: float = 600.0


_jwks_cache = _JWKSCache()


async def _ensure_jwks(issuer: str) -> PyJWKClient:
    now = time.time()
    if _jwks_cache.client and (now - _jwks_cache.fetched_at) < _jwks_cache.ttl:
        return _jwks_cache.client
    async with httpx.AsyncClient(timeout=10.0) as client:
        wk = await client.get(f"{issuer}/.well-known/openid-configuration")
        wk.raise_for_status()
        jwks_uri = wk.json()["jwks_uri"]
    _jwks_cache.client = PyJWKClient(jwks_uri)
    _jwks_cache.fetched_at = now
    return _jwks_cache.client


def _dev_principal(token: str) -> Principal:
    parts = token.split(".")
    if len(parts) < 3:
        raise AuthenticationError("Malformed dev token")
    _, user_id, role = parts[0], parts[1], parts[2]
    return Principal(
        user_id=user_id or "dev-user",
        tenant_id="default",
        email=f"{user_id}@dev.local",
        display_name=user_id,
        roles=(role,) if role else ("developer",),
        permissions=frozenset({"*"} if role == "admin" else set()),
    )


async def authenticate_bearer(
    authorization: Annotated[str | None, Header()] = None,
    settings: Annotated[BaseServiceSettings, Depends(get_settings)] = ...,
) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthenticationError("Missing bearer token")

    token = authorization.split(" ", 1)[1]

    # Dev fast-path.
    if settings.env != "prod" and token.startswith("dev."):
        return _dev_principal(token)

    jwks = await _ensure_jwks(settings.keycloak_issuer)
    try:
        signing_key = jwks.get_signing_key_from_jwt(token).key
        decoded = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=settings.keycloak_client_id,
            issuer=settings.keycloak_issuer,
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid access token", details={"reason": str(exc)}) from exc

    realm_roles = decoded.get("realm_access", {}).get("roles", [])
    return Principal(
        user_id=decoded["sub"],
        tenant_id=decoded.get("tenant_id", "default"),
        email=decoded.get("email"),
        display_name=decoded.get("name") or decoded.get("preferred_username"),
        roles=tuple(realm_roles),
        permissions=frozenset(decoded.get("permissions", [])),
    )
