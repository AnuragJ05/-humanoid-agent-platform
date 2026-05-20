"""Slack connector — uses slack_sdk if `SLACK_BOT_TOKEN` is set, else mock."""

from __future__ import annotations

from typing import Any

from app.env_resolve import getenv_for_connector
from app.registry import ActionSpec, ExecCtx


class SlackConnector:
    name = "slack"
    capabilities = ("connector:slack.read", "connector:slack.send")

    def __init__(self) -> None:
        self._token_cache: str | None = None
        self._client = None

    def _slack(self):
        tok = getenv_for_connector("slack", "SLACK_BOT_TOKEN")
        if tok != self._token_cache:
            self._token_cache = tok
            self._client = None
            if tok:
                try:
                    from slack_sdk.web.async_client import AsyncWebClient  # type: ignore[import-not-found]

                    self._client = AsyncWebClient(token=tok)
                except Exception:
                    self._client = None
        return self._client

    @property
    def live(self) -> bool:
        return self._slack() is not None

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec(name="post_message",   description="Post to a channel",         capability="connector:slack.send"),
            ActionSpec(name="update_message", description="Update a previous message", capability="connector:slack.send"),
            ActionSpec(name="add_reaction",   description="React to a message",        capability="connector:slack.send"),
            ActionSpec(name="list_channels",  description="List channels",             capability="connector:slack.read"),
        ]

    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict[str, Any]:
        if action == "post_message":
            channel = args.get("channel", "#hap-demo")
            text = args.get("text", "Hello from HAP.")
            if self.live:
                try:
                    res = await self._slack().chat_postMessage(channel=channel, text=text)  # type: ignore[union-attr]
                    return {"live": True, "ts": res["ts"], "channel": channel}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), "channel": channel, "text": text}
            return {"live": False, "mock": True, "ok": True, "channel": channel, "text": text}

        if action == "update_message":
            channel = args.get("channel", "#hap-demo")
            ts = args.get("ts")
            text = args.get("text", "(updated)")
            if not ts:
                return {"error": "missing 'ts'"}
            if self.live:
                try:
                    res = await self._slack().chat_update(channel=channel, ts=ts, text=text)  # type: ignore[union-attr]
                    return {"live": True, "ok": True, "channel": channel, "ts": res["ts"]}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), "channel": channel, "ts": ts, "text": text}
            return {"live": False, "mock": True, "ok": True, "channel": channel, "ts": ts, "text": text}

        if action == "add_reaction":
            channel = args.get("channel", "#hap-demo")
            ts = args.get("ts")
            name = args.get("name", "white_check_mark")
            if not ts:
                return {"error": "missing 'ts'"}
            if self.live:
                try:
                    await self._slack().reactions_add(channel=channel, timestamp=ts, name=name)  # type: ignore[union-attr]
                    return {"live": True, "ok": True, "channel": channel, "ts": ts, "name": name}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), "channel": channel, "ts": ts, "name": name}
            return {"live": False, "mock": True, "ok": True, "channel": channel, "ts": ts, "name": name}

        if action == "list_channels":
            if self.live:
                try:
                    res = await self._slack().conversations_list(limit=20, exclude_archived=True)  # type: ignore[union-attr]
                    return {"live": True, "channels": [{"id": c["id"], "name": c["name"]} for c in res["channels"]]}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_channels()}
            return {"live": False, "mock": True, **_mock_channels()}

        return {"connector": "slack", "action": action, "args": args, "stub": True}


def _mock_channels() -> dict[str, Any]:
    return {
        "channels": [
            {"id": "C0001", "name": "engineering"},
            {"id": "C0002", "name": "incidents"},
            {"id": "C0003", "name": "hap-demo"},
        ]
    }
