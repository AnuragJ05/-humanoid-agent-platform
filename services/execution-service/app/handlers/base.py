"""Capability handler protocol + registry.

Each handler declares the capability id(s) it serves and exposes a single
async `run(args, ctx)` method. The dispatcher in `main.py` looks the
capability up, enforces ticket-gated execution for mutators, and dispatches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable, Protocol


@dataclass(slots=True)
class HandlerContext:
    """Per-request context shared across handlers."""

    sandbox: Any
    """Shared `Sandbox` instance for handlers that shell out."""

    session_id: str
    user_id: str
    tenant_id: str
    request_id: str
    dry_run: bool = False
    """Honored by mutating handlers; read-only handlers ignore."""


@dataclass(slots=True)
class HandlerResult:
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0
    detail: str = ""
    """Free-text summary surfaced in audit + UI."""

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "duration_ms": self.duration_ms, "detail": self.detail, **self.data}


class CapabilityHandler(Protocol):
    capability: str
    """Capability id this handler serves (exact match)."""

    requires_ticket: bool
    """If true, the dispatcher requires a verified ExecutionTicket."""

    async def run(self, args: dict[str, Any], ctx: HandlerContext) -> HandlerResult: ...


class Registry:
    """Capability -> handler lookup."""

    def __init__(self) -> None:
        self._by_capability: dict[str, CapabilityHandler] = {}

    def register(self, handler: CapabilityHandler) -> None:
        cap = getattr(handler, "capability", None)
        if not cap:
            raise ValueError(f"handler missing capability: {handler!r}")
        self._by_capability[cap] = handler
        for alias in getattr(handler, "aliases", ()):
            self._by_capability[alias] = handler

    def get(self, capability: str) -> CapabilityHandler | None:
        return self._by_capability.get(capability)

    def matches(self, capability: str) -> CapabilityHandler | None:
        """Look up exact match, then a `name:*` family wildcard.

        e.g. "execution:k8s.apply:prod" falls through to "execution:k8s.apply"
        if no exact handler is registered.
        """
        if (h := self._by_capability.get(capability)) is not None:
            return h
        if ":" in capability:
            base = capability.rsplit(":", 1)[0]
            if base != capability:
                return self._by_capability.get(base)
        return None

    def all(self) -> Iterable[CapabilityHandler]:
        # Stable order, deduped (handlers may have aliases).
        seen: set[int] = set()
        out: list[CapabilityHandler] = []
        for h in self._by_capability.values():
            if id(h) in seen:
                continue
            seen.add(id(h))
            out.append(h)
        return out

    def capabilities(self) -> list[str]:
        return sorted(self._by_capability.keys())


registry = Registry()


__all__ = [
    "CapabilityHandler",
    "HandlerContext",
    "HandlerResult",
    "Registry",
    "registry",
]
