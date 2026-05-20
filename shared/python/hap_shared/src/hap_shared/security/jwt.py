"""Internal short-lived JWT issued by the gateway for service-to-service calls.

User-facing tokens (Keycloak access tokens) are validated separately in
auth-service via OIDC discovery + JWKS.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

import jwt

from hap_shared.errors import AuthenticationError


@dataclass(frozen=True, slots=True)
class InternalToken:
    sub: str
    tenant_id: str
    roles: tuple[str, ...]
    permissions: tuple[str, ...]
    request_id: str
    parent_trace_id: str | None
    issuer: str
    audience: str
    issued_at: int
    expires_at: int
    jti: str


def mint_internal_jwt(
    *,
    secret: str,
    alg: str,
    sub: str,
    tenant_id: str,
    roles: list[str],
    permissions: list[str],
    issuer: str,
    audience: str,
    request_id: str,
    parent_trace_id: str | None = None,
    ttl_seconds: int = 300,
) -> str:
    now = int(time.time())
    payload = {
        "sub": sub,
        "tid": tenant_id,
        "roles": list(roles),
        "perms": list(permissions),
        "rid": request_id,
        "ptr": parent_trace_id,
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "exp": now + ttl_seconds,
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, secret, algorithm=alg)


def decode_internal_jwt(
    token: str,
    *,
    secret: str,
    alg: str,
    expected_audience: str,
    expected_issuer: str | None = None,
    leeway: int = 5,
) -> InternalToken:
    try:
        decoded = jwt.decode(
            token,
            secret,
            algorithms=[alg],
            audience=expected_audience,
            issuer=expected_issuer,
            leeway=leeway,
            options={"require": ["exp", "iat", "sub", "aud", "iss", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Internal JWT expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid internal JWT", details={"reason": str(exc)}) from exc

    return InternalToken(
        sub=decoded["sub"],
        tenant_id=decoded.get("tid", "default"),
        roles=tuple(decoded.get("roles", [])),
        permissions=tuple(decoded.get("perms", [])),
        request_id=decoded.get("rid", ""),
        parent_trace_id=decoded.get("ptr"),
        issuer=decoded["iss"],
        audience=decoded["aud"],
        issued_at=decoded["iat"],
        expires_at=decoded["exp"],
        jti=decoded["jti"],
    )
