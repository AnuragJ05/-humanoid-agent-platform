"""Channel routing.

Resolves an `(event, severity)` pair to one or more channels for delivery.

Default rules (overridable by env vars):

| event prefix         | severity   | channels                    |
|----------------------|------------|-----------------------------|
| approval.requested   | *          | ws + slack (if configured)  |
| approval.decided     | *          | ws                          |
| task.completed       | info       | ws                          |
| task.failed          | warning    | ws + slack                  |
| alert.*              | critical   | ws + slack + teams + email  |
| (anything else)      | *          | ws                          |

Environment overrides:
    HAP_NOTIFY_ROUTES   JSON map of "<event>:<severity>" -> ["channel", ...]
                        Wildcards: "approval.*", "*:critical".
    HAP_NOTIFY_FALLBACK Comma-separated channel names if no rule matches.
                        Defaults to "ws".
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from dataclasses import dataclass

from app.channels.base import Severity


@dataclass(slots=True)
class _Rule:
    event_pattern: str
    severity: str
    channels: tuple[str, ...]

    def matches(self, event: str, severity: str) -> bool:
        return _glob(self.event_pattern, event) and _glob(self.severity, severity)


def _glob(pattern: str, value: str) -> bool:
    if pattern == "*" or pattern == value:
        return True
    if pattern.endswith(".*"):
        return value.startswith(pattern[:-1])
    return False


_DEFAULT_RULES: tuple[_Rule, ...] = (
    _Rule("approval.requested", "*",        ("ws", "slack")),
    _Rule("approval.decided",   "*",        ("ws",)),
    _Rule("task.failed",        "*",        ("ws", "slack")),
    _Rule("task.completed",     "*",        ("ws",)),
    _Rule("alert.*",            "critical", ("ws", "slack", "teams", "email")),
    _Rule("alert.*",            "warning",  ("ws", "slack")),
    _Rule("alert.*",            "info",     ("ws",)),
)


class Router:
    def __init__(self) -> None:
        env = os.getenv("HAP_NOTIFY_ROUTES")
        self._fallback = tuple(
            c.strip() for c in os.getenv("HAP_NOTIFY_FALLBACK", "ws").split(",") if c.strip()
        )
        custom: list[_Rule] = []
        if env:
            try:
                data = json.loads(env)
                for key, channels in data.items():
                    ev, _, sev = key.partition(":")
                    custom.append(_Rule(ev or "*", sev or "*", tuple(channels)))
            except Exception:
                # Malformed env var — fall back to defaults rather than crashing the service.
                custom = []
        # Custom rules win over defaults; we prepend.
        self._rules: tuple[_Rule, ...] = tuple(custom) + _DEFAULT_RULES

    def route(
        self, *, event: str, severity: Severity, available: Iterable[str]
    ) -> list[str]:
        available_set = set(available)
        for r in self._rules:
            if r.matches(event, severity):
                resolved = [c for c in r.channels if c in available_set]
                if resolved:
                    return resolved
        return [c for c in self._fallback if c in available_set]


__all__ = ["Router"]
