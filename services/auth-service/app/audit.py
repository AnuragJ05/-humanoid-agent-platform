"""Best-effort audit hook for RBAC mutations.

Every role / user / binding mutation fires-and-forgets to audit-service so the
hash-chained log captures who changed what. Failures are logged but never
block the user's request.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx


def _get_logger(name: str):
    try:
        from hap_shared.logging import get_logger as _gl  # type: ignore[import-not-found]

        return _gl(name)
    except Exception:
        return logging.getLogger(name)


_log = _get_logger("hap.auth.audit")


class AuditHook:
    def __init__(self) -> None:
        self._http = httpx.AsyncClient(timeout=5.0)

    async def aclose(self) -> None:
        await self._http.aclose()

    def fire_and_forget(
        self,
        *,
        principal,
        action: str,
        target: str,
        payload: dict[str, Any],
    ) -> None:
        asyncio.create_task(self._send(principal, action, target, payload))

    async def _send(self, principal, action: str, target: str, payload: dict[str, Any]) -> None:
        try:
            from hap_shared.config import get_settings  # type: ignore[import-not-found]
            from hap_shared.security.jwt import mint_internal_jwt  # type: ignore[import-not-found]

            s = get_settings()
            token = mint_internal_jwt(
                secret=s.internal_jwt_secret,
                alg=s.internal_jwt_alg,
                sub=principal.user_id,
                tenant_id=principal.tenant_id,
                roles=list(principal.roles),
                permissions=list(principal.permissions),
                issuer=f"hap://{s.service_name}",
                audience="audit-service",
                request_id=getattr(principal, "request_id", None) or "",
                ttl_seconds=s.internal_jwt_ttl_seconds,
            )
            await self._http.post(
                f"{s.audit_service_url}/events",
                json={
                    "actor_kind": "user",
                    "actor_id": principal.user_id if _looks_like_uuid(principal.user_id) else None,
                    "action": action,
                    "target": target,
                    "payload": payload,
                    "request_id": getattr(principal, "request_id", None),
                },
                headers={"X-Internal-Token": token},
            )
        except Exception as exc:
            _log.debug("auth.audit_post_failed", extra={"error": str(exc), "action": action})


def _looks_like_uuid(s: str | None) -> bool:
    if not s:
        return False
    try:
        import uuid as _uuid

        _uuid.UUID(s)
        return True
    except (ValueError, TypeError):
        return False


__all__ = ["AuditHook"]
