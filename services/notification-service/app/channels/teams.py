"""Microsoft Teams channel — posts a MessageCard to an incoming webhook URL.

Live mode requires either:
- `TEAMS_WEBHOOK_URL`  (a single tenant-default webhook), OR
- `envelope.target` set to a webhook URL (per-team routing).

The envelope target wins when both are present.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from app.channels.base import DeliveryResult, NotificationEnvelope, truncate


_THEME_COLOR = {
    "info":     "0078D4",
    "warning":  "FFA500",
    "critical": "C00000",
}


class TeamsChannel:
    name = "teams"

    def __init__(self) -> None:
        self._default_webhook = os.getenv("TEAMS_WEBHOOK_URL")
        self._http = httpx.AsyncClient(timeout=10.0)

    @property
    def live(self) -> bool:
        return bool(self._default_webhook)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def send(self, envelope: NotificationEnvelope) -> DeliveryResult:
        webhook = envelope.target if envelope.target.startswith("http") else self._default_webhook

        card = _message_card(envelope)

        if not webhook:
            return DeliveryResult(
                ok=True,
                channel=self.name,
                target=envelope.target or "(default)",
                detail="mock",
                extra={"mock": True, "card": card},
            )

        try:
            r = await self._http.post(webhook, json=card)
            if r.status_code == 200:
                return DeliveryResult(ok=True, channel=self.name, target=envelope.target or webhook, detail="ok")
            transient = r.status_code in {408, 429, 500, 502, 503, 504}
            return DeliveryResult(
                ok=False,
                channel=self.name,
                target=envelope.target or webhook,
                detail=f"HTTP {r.status_code}: {truncate(r.text, 200)}",
                transient=transient,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            return DeliveryResult(
                ok=False, channel=self.name, target=envelope.target or webhook,
                detail=f"network: {exc}", transient=True,
            )
        except Exception as exc:
            return DeliveryResult(
                ok=False, channel=self.name, target=envelope.target or webhook,
                detail=str(exc), transient=False,
            )


def _message_card(env: NotificationEnvelope) -> dict[str, Any]:
    facts: list[dict[str, str]] = []
    for k in ("event", "task_id", "approval_id", "step_id", "capability"):
        v = env.context.get(k) if k != "event" else env.event
        if v:
            facts.append({"name": k, "value": truncate(str(v), 120)})

    return {
        "@type": "MessageCard",
        "@context": "https://schema.org/extensions",
        "themeColor": _THEME_COLOR.get(env.severity, "0078D4"),
        "summary": truncate(env.subject, 100),
        "title": truncate(env.subject, 200),
        "text": truncate(env.body_html or env.body_text, 3000),
        "sections": [{"facts": facts}] if facts else [],
    }


__all__ = ["TeamsChannel"]
