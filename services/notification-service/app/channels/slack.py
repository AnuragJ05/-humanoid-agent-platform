"""Slack channel — uses slack_sdk's AsyncWebClient when SLACK_BOT_TOKEN is set."""

from __future__ import annotations

import os
from typing import Any

from app.channels.base import DeliveryResult, NotificationEnvelope, truncate


_SEVERITY_EMOJI = {"info": ":information_source:", "warning": ":warning:", "critical": ":rotating_light:"}


class SlackChannel:
    name = "slack"

    def __init__(self) -> None:
        self._token = os.getenv("SLACK_BOT_TOKEN")
        self._client = None
        if self._token:
            try:
                from slack_sdk.web.async_client import AsyncWebClient  # type: ignore[import-not-found]

                self._client = AsyncWebClient(token=self._token)
            except Exception:
                self._client = None

    @property
    def live(self) -> bool:
        return self._client is not None

    async def send(self, envelope: NotificationEnvelope) -> DeliveryResult:
        emoji = _SEVERITY_EMOJI.get(envelope.severity, ":bell:")
        text = f"{emoji} *{envelope.subject}*\n{truncate(envelope.body_text, 1500)}"

        if not self.live:
            return DeliveryResult(
                ok=True,
                channel=self.name,
                target=envelope.target,
                detail="mock",
                extra={"mock": True, "preview": text},
            )

        try:
            res = await self._client.chat_postMessage(  # type: ignore[union-attr]
                channel=envelope.target,
                text=text,
                blocks=_blocks(envelope),
            )
            return DeliveryResult(
                ok=True,
                channel=self.name,
                target=envelope.target,
                detail="ok",
                extra={"ts": res.get("ts")},
            )
        except Exception as exc:
            transient = _is_transient_slack(exc)
            return DeliveryResult(
                ok=False,
                channel=self.name,
                target=envelope.target,
                detail=str(exc),
                transient=transient,
            )


def _blocks(env: NotificationEnvelope) -> list[dict[str, Any]]:
    """Render Slack Block Kit JSON for richer surfacing."""
    emoji = _SEVERITY_EMOJI.get(env.severity, ":bell:")
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"{emoji} {env.subject}"[:150]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": truncate(env.body_text, 2900)}},
    ]
    fields: list[dict[str, str]] = []
    for k in ("task_id", "approval_id", "step_id", "capability"):
        v = env.context.get(k)
        if v:
            fields.append({"type": "mrkdwn", "text": f"*{k}*\n`{truncate(str(v), 80)}`"})
    if fields:
        blocks.append({"type": "section", "fields": fields[:8]})
    blocks.append({"type": "context", "elements": [
        {"type": "mrkdwn", "text": f"event: `{env.event}` · severity: `{env.severity}`"}
    ]})
    return blocks


def _is_transient_slack(exc: Exception) -> bool:
    msg = str(exc).lower()
    if "ratelimited" in msg or "rate_limited" in msg or "timeout" in msg:
        return True
    if "503" in msg or "502" in msg or "504" in msg:
        return True
    return False


__all__ = ["SlackChannel"]
