"""Tiny Redis pub/sub helper for cross-service realtime events."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import redis.asyncio as redis_async

from hap_shared.config import get_settings


def channel_user(tenant_id: str, user_id: str) -> str:
    return f"hap:rt:{tenant_id}:u:{user_id}"


def channel_session(session_id: str) -> str:
    return f"hap:rt:s:{session_id}"


class RealtimeBus:
    def __init__(self, *, url: str | None = None) -> None:
        self._url = url or get_settings().redis_url
        self._pub = redis_async.from_url(self._url, decode_responses=True)

    async def aclose(self) -> None:
        await self._pub.aclose()

    async def publish(self, channel: str, event: dict[str, Any]) -> int:
        return int(await self._pub.publish(channel, json.dumps(event, default=str)))

    async def subscribe(self, *channels: str) -> AsyncIterator[dict[str, Any]]:
        sub = self._pub.pubsub()
        await sub.subscribe(*channels)
        try:
            async for msg in sub.listen():
                if msg.get("type") != "message":
                    continue
                try:
                    yield json.loads(msg["data"])
                except (TypeError, ValueError):
                    yield {"raw": msg.get("data")}
        finally:
            await sub.unsubscribe(*channels)
            await sub.aclose()
