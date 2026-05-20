"""Channel protocol + shared types.

Every adapter implements the same minimal surface:

    name: str
    live: bool                      # True if real creds are wired up
    async def send(envelope: NotificationEnvelope) -> DeliveryResult

`DeliveryResult.transient` distinguishes retryable failures (network blips,
SMTP 4xx) from permanent ones (template render error, 4xx auth). The retry
loop in `delivery.py` uses that flag.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


Severity = Literal["info", "warning", "critical"]


@dataclass(slots=True)
class NotificationEnvelope:
    """Everything a channel needs to render and send one notification."""

    target: str
    """Channel-specific addressee — Slack channel id, email address, MS Teams team, etc."""

    subject: str
    body_text: str
    body_html: str | None = None
    severity: Severity = "info"
    event: str = "alert.generic"
    """Logical event type — surfaces in delivery logs and audit trail."""

    context: dict[str, Any] = field(default_factory=dict)
    """Original template context (for debug + audit)."""

    request_id: str | None = None
    tenant_id: str | None = None


@dataclass(slots=True)
class DeliveryResult:
    ok: bool
    channel: str
    target: str
    detail: str = ""
    transient: bool = False
    """If true, the orchestrator may retry this delivery."""

    extra: dict[str, Any] = field(default_factory=dict)


class Channel(Protocol):
    name: str
    live: bool

    async def send(self, envelope: NotificationEnvelope) -> DeliveryResult: ...


def truncate(s: str, limit: int = 600) -> str:
    if s is None:
        return ""
    return s if len(s) <= limit else s[: limit - 1] + "\u2026"
