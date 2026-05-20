"""Generic upstream proxy with auth-token re-minting and tracing propagation."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from hap_shared.config import get_settings
from hap_shared.logging import bind_context, get_logger
from hap_shared.security.jwt import mint_internal_jwt
from hap_shared.security.principal import Principal

_log = get_logger("hap.gateway.proxy")
_HOP_HEADERS = {
    "connection",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


class UpstreamProxy:
    def __init__(self, *, timeout: float = 30.0) -> None:
        self._client = httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def forward(
        self,
        request: Request,
        upstream_base: str,
        upstream_path: str,
        principal: Principal,
        target_service: str,
    ) -> StreamingResponse:
        settings = get_settings()
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        bind_context(request_id=request_id, upstream=target_service)

        internal_token = mint_internal_jwt(
            secret=settings.internal_jwt_secret,
            alg=settings.internal_jwt_alg,
            sub=principal.user_id,
            tenant_id=principal.tenant_id,
            roles=list(principal.roles),
            permissions=list(principal.permissions),
            issuer=f"hap://{settings.service_name}",
            audience=target_service,
            request_id=request_id,
            ttl_seconds=settings.internal_jwt_ttl_seconds,
        )

        headers: dict[str, str] = {
            k: v for k, v in request.headers.items() if k.lower() not in _HOP_HEADERS
        }
        headers["X-Internal-Token"] = internal_token
        headers["X-Request-ID"] = request_id
        headers.pop("authorization", None)

        url = f"{upstream_base.rstrip('/')}/{upstream_path.lstrip('/')}"
        body = await request.body()
        try:
            upstream = await self._client.send(
                self._client.build_request(
                    request.method,
                    url,
                    params=request.query_params,
                    headers=headers,
                    content=body,
                ),
                stream=True,
            )
        except httpx.RequestError as exc:
            _log.warning("upstream.unreachable", error=str(exc), upstream=target_service)
            raise HTTPException(status_code=502, detail=f"Upstream {target_service} unreachable")

        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers={
                k: v
                for k, v in upstream.headers.items()
                if k.lower() not in _HOP_HEADERS
            },
            background=BackgroundTask(upstream.aclose),
            media_type=upstream.headers.get("content-type"),
        )

    async def call_json(
        self,
        method: str,
        upstream_base: str,
        upstream_path: str,
        *,
        principal: Principal,
        target_service: str,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> httpx.Response:
        settings = get_settings()
        rid = request_id or str(uuid.uuid4())
        token = mint_internal_jwt(
            secret=settings.internal_jwt_secret,
            alg=settings.internal_jwt_alg,
            sub=principal.user_id,
            tenant_id=principal.tenant_id,
            roles=list(principal.roles),
            permissions=list(principal.permissions),
            issuer=f"hap://{settings.service_name}",
            audience=target_service,
            request_id=rid,
        )
        url = f"{upstream_base.rstrip('/')}/{upstream_path.lstrip('/')}"
        return await self._client.request(
            method,
            url,
            json=json,
            params=params,
            headers={"X-Internal-Token": token, "X-Request-ID": rid},
        )
