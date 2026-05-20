"""Common FastAPI dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header

from hap_shared.config import BaseServiceSettings, get_settings
from hap_shared.errors import AuthenticationError
from hap_shared.security.jwt import decode_internal_jwt
from hap_shared.security.principal import Principal


def _settings() -> BaseServiceSettings:
    return get_settings()


def get_principal(
    authorization: Annotated[str | None, Header()] = None,
    x_internal_token: Annotated[str | None, Header(alias="X-Internal-Token")] = None,
    settings: Annotated[BaseServiceSettings, Depends(_settings)] = ...,
) -> Principal:
    """Resolve the authenticated principal from headers.

    Internal tokens (X-Internal-Token) are verified locally with the shared
    secret. End-user Bearer tokens are validated by auth-service; in this dep
    we trust the gateway has already minted an internal token from them.
    """
    token = x_internal_token
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1]
    if not token:
        raise AuthenticationError("No credentials supplied")

    decoded = decode_internal_jwt(
        token,
        secret=settings.internal_jwt_secret,
        alg=settings.internal_jwt_alg,
        expected_audience=settings.service_name,
    )
    return Principal(
        user_id=decoded.sub,
        tenant_id=decoded.tenant_id,
        roles=decoded.roles,
        permissions=frozenset(decoded.permissions),
        request_id=decoded.request_id,
        parent_trace_id=decoded.parent_trace_id,
    )


def require_permission(capability: str):
    """Factory: dependency that enforces a capability on the resolved principal."""

    def _enforcer(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        principal.require_permission(capability)
        return principal

    return _enforcer
