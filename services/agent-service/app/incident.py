"""Incident controller — orchestrates kill switch + drain across the fleet.

State machine:

    running ──drain()──► draining ──kill_all()──► killed
       ▲                    │                       │
       └─resume()───────────┴───────resume()────────┘

While in `draining`, new task POSTs are rejected with 503 but in-flight
drives are allowed to finish. While in `killed`, new POSTs are rejected
AND every in-flight drive is cancelled. Resume returns to `running`.

Granular kills (single task / session / user) work in any state — the
orchestrator's tracker decides what's running and the controller cancels
those handles directly.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

import httpx


def _get_logger(name: str):
    try:
        from hap_shared.logging import get_logger as _gl  # type: ignore[import-not-found]

        return _gl(name)
    except Exception:
        return logging.getLogger(name)


_log = _get_logger("hap.agent.incident")


IncidentState = Literal["running", "draining", "killed"]


@dataclass
class IncidentSnapshot:
    state: IncidentState = "running"
    last_actor: str | None = None
    last_reason: str | None = None
    changed_at: float | None = None
    """Wall-clock seconds when the state last transitioned."""

    in_flight: int = 0
    last_kill_results: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "last_actor": self.last_actor,
            "last_reason": self.last_reason,
            "changed_at": self.changed_at,
            "in_flight": self.in_flight,
            "last_kill_results": self.last_kill_results,
            "accepting_new_tasks": self.state == "running",
        }


class IncidentController:
    """Single source of truth for the kill-switch state."""

    def __init__(
        self,
        *,
        orchestrator,
        audit: Callable[[str, str, dict[str, Any]], Awaitable[None]] | None = None,
        downstream: "DownstreamKill | None" = None,
    ) -> None:
        self._orch = orchestrator
        self._audit = audit
        self._downstream = downstream
        self._snapshot = IncidentSnapshot()

    @property
    def state(self) -> IncidentState:
        return self._snapshot.state

    def snapshot(self) -> dict[str, Any]:
        self._snapshot.in_flight = self._orch.running_count()
        return self._snapshot.as_dict()

    def is_accepting_new_tasks(self) -> bool:
        return self._snapshot.state == "running"

    # ── transitions ───────────────────────────────────────────────────
    async def drain(self, *, actor: str, reason: str | None = None) -> dict[str, Any]:
        return await self._transition("draining", actor=actor, reason=reason)

    async def resume(self, *, actor: str, reason: str | None = None) -> dict[str, Any]:
        return await self._transition("running", actor=actor, reason=reason)

    async def kill_all(
        self,
        *,
        actor: str,
        reason: str | None = None,
        downstream: bool = True,
    ) -> dict[str, Any]:
        cancelled = self._orch.cancel_all()
        result = await self._transition(
            "killed", actor=actor, reason=reason,
            extra={"in_flight_cancelled": cancelled},
        )
        if downstream and self._downstream is not None:
            ds = await self._downstream.fanout(actor=actor, reason=reason or "fleet kill")
            self._snapshot.last_kill_results = {**(self._snapshot.last_kill_results or {}), **ds}
            result["downstream"] = ds
        return result

    async def kill_task(self, task_id: str, *, actor: str) -> dict[str, Any]:
        ok = self._orch.cancel_task(task_id)
        await self._emit_audit("incident.kill_task", task_id, {"ok": ok})
        return {"ok": ok, "task_id": task_id}

    async def kill_session(self, session_id: str, *, actor: str) -> dict[str, Any]:
        n = self._orch.cancel_session(session_id)
        await self._emit_audit("incident.kill_session", session_id, {"cancelled": n})
        return {"cancelled": n, "session_id": session_id}

    async def kill_user(self, user_id: str, *, actor: str) -> dict[str, Any]:
        n = self._orch.cancel_user(user_id)
        await self._emit_audit("incident.kill_user", user_id, {"cancelled": n})
        return {"cancelled": n, "user_id": user_id}

    # ── internals ─────────────────────────────────────────────────────
    async def _transition(
        self,
        target: IncidentState,
        *,
        actor: str,
        reason: str | None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        previous = self._snapshot.state
        self._snapshot.state = target
        self._snapshot.last_actor = actor
        self._snapshot.last_reason = reason
        self._snapshot.changed_at = time.time()
        if extra:
            self._snapshot.last_kill_results = {**(self._snapshot.last_kill_results or {}), **extra}
        await self._emit_audit(
            f"incident.{target}",
            "fleet",
            {"from": previous, "to": target, "reason": reason, **(extra or {})},
        )
        return {"state": target, "from": previous, **(extra or {})}

    async def _emit_audit(self, action: str, target: str, payload: dict[str, Any]) -> None:
        if self._audit is None:
            return
        try:
            await self._audit(action, target, payload)
        except Exception as exc:
            _log.warning("incident.audit_failed", extra={"error": str(exc)})


# ── downstream fanout ────────────────────────────────────────────────────
@dataclass
class DownstreamKill:
    """Calls execution-service and security-service to clean up resources.

    Both calls are best-effort. We collect their results into a single dict
    so the IncidentCommand UI can show what worked and what didn't.
    """

    execution_url: str
    security_url: str
    mint_jwt: Callable[[str, str], str]
    """Callable: (audience, request_id) -> internal JWT string."""

    timeout_s: float = 10.0

    async def fanout(self, *, actor: str, reason: str) -> dict[str, Any]:
        request_id = str(uuid.uuid4())
        out: dict[str, Any] = {}
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            out["execution"] = await _safe_post(
                client, f"{self.execution_url}/admin/kill_all",
                token=self.mint_jwt("execution-service", request_id),
                request_id=request_id,
                body={"actor": actor, "reason": reason},
            )
            out["security_vault"] = await _safe_post(
                client, f"{self.security_url}/admin/vault/revoke_all",
                token=self.mint_jwt("security-service", request_id),
                request_id=request_id,
                body={"actor": actor, "reason": reason},
            )
        return out


async def _safe_post(
    client: httpx.AsyncClient,
    url: str,
    *,
    token: str,
    request_id: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    try:
        r = await client.post(
            url,
            json=body,
            headers={"X-Internal-Token": token, "X-Request-ID": request_id},
        )
        return {"status_code": r.status_code, "ok": r.is_success, "body": _safe_json(r)}
    except Exception as exc:
        return {"status_code": 0, "ok": False, "error": str(exc)[:300]}


def _safe_json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except Exception:
        return r.text[:500]


def is_new_task_post(method: str, path: str) -> bool:
    """True for POSTs that *start* a new agent task (the only thing the
    kill-switch middleware gates).

    Lives in this module rather than `main.py` so unit tests can import it
    without dragging in the FastAPI app's heavy transitive imports.
    """
    if method != "POST":
        return False
    if path.startswith("/sessions/") and path.endswith("/messages"):
        return True
    if path.startswith("/scenarios/") and path.endswith("/run"):
        return True
    return False


__all__ = [
    "DownstreamKill",
    "IncidentController",
    "IncidentSnapshot",
    "IncidentState",
    "is_new_task_post",
]
