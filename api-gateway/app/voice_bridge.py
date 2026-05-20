"""Authenticated WebSocket bridge from the gateway to voice-service.

Browsers can't attach an `Authorization` header to a WebSocket upgrade, so
the client passes the bearer in the first JSON frame just like the realtime
endpoint:

    { "type": "auth", "token": "<bearer>" }

We validate it, mint an internal JWT, and open an upstream WebSocket to
`voice-service` carrying that internal token in the upgrade `Authorization`
header. Then we shovel frames in both directions until either side closes.

Two routes mount this:
    /api/voice/ws/stt  -> voice-service /ws/stt
    /api/voice/ws/tts  -> voice-service /ws/tts
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from urllib.parse import urlsplit, urlunsplit

from fastapi import WebSocket, WebSocketDisconnect

from hap_shared.config import get_settings
from hap_shared.logging import get_logger
from hap_shared.security.jwt import mint_internal_jwt

from app.auth import authenticate_bearer

_log = get_logger("hap.gateway.voice")


def _ws_url(http_base: str, path: str) -> str:
    """Convert http://host:port to ws://host:port preserving auth/path/query."""
    parts = urlsplit(http_base)
    scheme = "wss" if parts.scheme == "https" else "ws"
    return urlunsplit((scheme, parts.netloc, path, "", ""))


async def voice_ws_bridge(client_ws: WebSocket, upstream_path: str) -> None:
    """Bridge a browser WebSocket to a voice-service upstream WS endpoint."""
    await client_ws.accept()
    settings = get_settings()

    # 1) Auth — same protocol as /api/realtime/ws.
    try:
        first = await asyncio.wait_for(client_ws.receive_text(), timeout=5.0)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        await client_ws.close(code=4401, reason="auth timeout")
        return

    try:
        msg = json.loads(first)
    except json.JSONDecodeError:
        await client_ws.close(code=4400, reason="bad frame")
        return

    if msg.get("type") != "auth" or not msg.get("token"):
        await client_ws.close(code=4401, reason="auth required")
        return

    try:
        principal = await authenticate_bearer(
            authorization=f"Bearer {msg['token']}", settings=settings,
        )
    except Exception as exc:
        _log.warning("voice.ws.auth_failed", error=str(exc))
        await client_ws.close(code=4401, reason="auth failed")
        return

    # 2) Mint an internal JWT for voice-service.
    request_id = str(uuid.uuid4())
    token = mint_internal_jwt(
        secret=settings.internal_jwt_secret,
        alg=settings.internal_jwt_alg,
        sub=principal.user_id,
        tenant_id=principal.tenant_id,
        roles=list(principal.roles),
        permissions=list(principal.permissions),
        issuer=f"hap://{settings.service_name}",
        audience="voice-service",
        request_id=request_id,
        ttl_seconds=settings.internal_jwt_ttl_seconds,
    )

    upstream_url = _ws_url(settings.voice_service_url, upstream_path)

    # 3) Open the upstream WS and shovel frames both ways.
    try:
        import websockets  # type: ignore[import-not-found]
    except ImportError:
        await client_ws.send_text(json.dumps({"type": "error", "detail": "websockets lib missing in gateway"}))
        await client_ws.close(code=1011)
        return

    try:
        upstream = await websockets.connect(
            upstream_url,
            additional_headers={
                "X-Internal-Token": token,
                "X-Request-ID": request_id,
            },
            max_size=2 ** 24,
            open_timeout=10.0,
        )
    except Exception as exc:
        _log.warning("voice.ws.upstream_unreachable", error=str(exc), url=upstream_url)
        await client_ws.send_text(json.dumps({"type": "error", "detail": f"upstream unreachable: {exc}"}))
        await client_ws.close(code=1011)
        return

    async def _client_to_upstream() -> None:
        try:
            while True:
                frame = await client_ws.receive()
                if frame.get("type") == "websocket.disconnect":
                    return
                if "bytes" in frame and frame["bytes"] is not None:
                    await upstream.send(frame["bytes"])
                elif "text" in frame and frame["text"] is not None:
                    await upstream.send(frame["text"])
        except WebSocketDisconnect:
            return
        except Exception as exc:
            _log.warning("voice.ws.client_pipe_error", error=str(exc))

    async def _upstream_to_client() -> None:
        try:
            async for raw in upstream:
                if isinstance(raw, (bytes, bytearray)):
                    await client_ws.send_bytes(bytes(raw))
                else:
                    await client_ws.send_text(raw)
        except Exception as exc:
            _log.warning("voice.ws.upstream_pipe_error", error=str(exc))

    pipes = (
        asyncio.create_task(_client_to_upstream()),
        asyncio.create_task(_upstream_to_client()),
    )
    try:
        done, pending = await asyncio.wait(pipes, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        for t in pending:
            with contextlib.suppress(BaseException):
                await t
    finally:
        with contextlib.suppress(Exception):
            await upstream.close()
        with contextlib.suppress(Exception):
            await client_ws.close()
