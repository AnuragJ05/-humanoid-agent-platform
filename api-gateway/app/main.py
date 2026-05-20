"""HAP API Gateway — single ingress for the platform.

Responsibilities:
- Validate user access tokens (Keycloak OIDC).
- Mint short-lived internal JWTs per upstream service.
- Per-user / per-IP rate limiting.
- Generic streaming proxy with hop-by-hop header stripping.
- Structured logging + OpenTelemetry context propagation.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Annotated, AsyncIterator

from fastapi import Depends, FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from hap_shared.errors import NotFoundError
from hap_shared.fastapi import create_app
from hap_shared.logging import get_logger
from hap_shared.security.principal import Principal

from app.auth import authenticate_bearer
from app.config import get_gateway_settings
from app.proxy import UpstreamProxy
from app.rate_limit import TokenBucket
from app.realtime import realtime_endpoint
from app.routes import build_routes, match_route
from app.voice_bridge import voice_ws_bridge

_log = get_logger("hap.gateway")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_gateway_settings()
    proxy = UpstreamProxy(timeout=settings.request_timeout_seconds)
    bucket = TokenBucket(settings.redis_url, per_minute=settings.rate_limit_per_minute)
    routes = build_routes()
    app.state.proxy = proxy
    app.state.bucket = bucket
    app.state.routes = routes
    _log.info("gateway.start", routes=[r.prefix for r in routes])
    try:
        yield
    finally:
        await proxy.aclose()
        await bucket.aclose()
        _log.info("gateway.stop")


app = create_app(
    service_name="api-gateway",
    version="0.1.0",
    description="HAP API Gateway — auth, rate limit, routing, streaming.",
    extra_lifespan=_lifespan,
)

settings = get_gateway_settings()

# CORS for HTTP. WebSocket routes must annotate `websocket: WebSocket`; otherwise
# FastAPI treats the parameter as a query field and rejects the handshake (403).
_cors: dict = {
    "allow_origins": settings.cors_origins,
    "allow_credentials": True,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
    "expose_headers": ["X-Request-ID"],
}
if settings.env != "prod":
    _cors["allow_origin_regex"] = r"https?://[^\s]+"

app.add_middleware(CORSMiddleware, **_cors)


@app.websocket("/api/realtime/ws")
async def realtime_ws(websocket: WebSocket) -> None:
    await realtime_endpoint(websocket)


@app.websocket("/api/voice/ws/stt")
async def voice_stt_ws(websocket: WebSocket) -> None:
    await voice_ws_bridge(websocket, "/ws/stt")


@app.websocket("/api/voice/ws/tts")
async def voice_tts_ws(websocket: WebSocket) -> None:
    await voice_ws_bridge(websocket, "/ws/tts")


@app.api_route(
    "/api/{full_path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
async def proxy_route(
    full_path: str,
    request: Request,
    principal: Annotated[Principal, Depends(authenticate_bearer)],
):
    bucket: TokenBucket = app.state.bucket
    await bucket.allow(TokenBucket.key_for(request, principal.user_id))

    routes = app.state.routes
    matched = match_route("/api/" + full_path, routes)
    if not matched:
        raise NotFoundError(f"No route for /api/{full_path}")

    route, sub = matched
    proxy: UpstreamProxy = app.state.proxy
    return await proxy.forward(
        request=request,
        upstream_base=route.upstream_base_url,
        upstream_path=sub,
        principal=principal,
        target_service=route.upstream_name,
    )
