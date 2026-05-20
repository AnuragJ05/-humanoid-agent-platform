"""WebSocket bridge: client subscribes to its user's Redis pub/sub channel.

Auth: client sends `{"type": "auth", "token": "<bearer>"}` as the first frame.
We validate the token via the same logic as the HTTP path, then start
forwarding events from `hap:rt:<tenant>:u:<user>` to the WebSocket.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from hap_shared.config import get_settings
from hap_shared.logging import get_logger
from hap_shared.realtime import RealtimeBus, channel_user

from app.auth import authenticate_bearer

_log = get_logger("hap.gateway.ws")


async def _safe_ws_close(ws: WebSocket, *, code: int, reason: str) -> None:
    """Avoid ``RuntimeError`` when the peer already closed the socket (double-close)."""
    try:
        await ws.close(code=code, reason=reason)
    except (RuntimeError, WebSocketDisconnect):
        return


async def realtime_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    settings = get_settings()
    try:
        first = await asyncio.wait_for(ws.receive_text(), timeout=15.0)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        await _safe_ws_close(ws, code=4401, reason="auth timeout")
        return

    try:
        msg = json.loads(first)
    except json.JSONDecodeError:
        await _safe_ws_close(ws, code=4400, reason="bad frame")
        return

    if msg.get("type") != "auth" or not msg.get("token"):
        await _safe_ws_close(ws, code=4401, reason="auth required")
        return

    try:
        principal = await authenticate_bearer(
            authorization=f"Bearer {msg['token']}",
            settings=settings,
        )
    except Exception as exc:
        _log.warning("ws.auth_failed", error=str(exc))
        await _safe_ws_close(ws, code=4401, reason="auth failed")
        return

    await ws.send_text(
        json.dumps(
            {
                "type": "ready",
                "user_id": principal.user_id,
                "tenant_id": principal.tenant_id,
                "channel": channel_user(principal.tenant_id, principal.user_id),
            }
        )
    )

    bus = RealtimeBus()
    ch = channel_user(principal.tenant_id, principal.user_id)
    forward_task: asyncio.Task[None] | None = None

    async def _forward() -> None:
        try:
            async for event in bus.subscribe(ch):
                await ws.send_text(json.dumps(event, default=str))
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            _log.warning("ws.forward_error", error=str(exc))

    try:
        forward_task = asyncio.create_task(_forward())
        # Drain inbound (mostly pings).
        while True:
            try:
                _ = await ws.receive_text()
            except WebSocketDisconnect:
                break
    finally:
        if forward_task:
            forward_task.cancel()
        await bus.aclose()
