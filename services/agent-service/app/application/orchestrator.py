"""Orchestrator — coordinates role agents, persists state, drives approvals.

Loop per step:
  1. classify via security-service
  2. if auto_approve (and user did not request mandatory approval) → execute directly
  3. else → request approval, subscribe to user channel, await decision
     - on approved: receive signed ticket, call execution-service with X-Execution-Ticket
     - on rejected/expired: mark step failed, abort task

Realtime events streamed to the SSE caller AND published to the user's Redis
channel so the UI receives them even if the SSE connection drops.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker

from hap_shared.config import get_settings
from hap_shared.db import AgentSession, Approval, IdentityResolver, Task, TaskStep
from hap_shared.errors import UpstreamError
from hap_shared.logging import bind_context, get_logger
from hap_shared.realtime import RealtimeBus, channel_user
from hap_shared.security.jwt import mint_internal_jwt
from hap_shared.security.principal import Principal

from app.domain.agents import resolve_agent
from app.domain.llm import LLMPlanner, LLMRouter, build_default_chain

_log = get_logger("hap.agent.orchestrator")


def _looks_like_uuid(s: str | None) -> bool:
    if not s:
        return False
    try:
        uuid.UUID(s)
        return True
    except (ValueError, TypeError):
        return False


_DESKTOP_WRITE_SUBACTIONS = frozenset(
    {
        "mkdir_under_profile",
        "open_url",
        "open_url_chrome",
        "open_explorer",
        "run_allowed_command",
        "write_text_under_profile",
    }
)
_DESKTOP_READ_SUBACTIONS = frozenset({"bridge_status", "read_text_under_profile"})
# ``_call_connector`` used ``capability.split(".", 1)[-1]`` as a fallback for the
# tool-connector ``action`` field. For ``connector:desktop.write`` that yields
# ``write``, which is not a real bridge sub-action — LLM plans that omit
# ``args["action"]`` then hit ``unknown_action`` in the desktop connector.
_BAD_DESKTOP_WRITE_FALLBACK = frozenset({"", "write", "desktop.write"})


def _coalesce_desktop_write_relative_path(out: dict[str, Any]) -> None:
    """Map common LLM keys (path, folder, …) into ``relative_path`` when unset."""
    if str(out.get("relative_path") or "").strip():
        return
    for key in ("path", "folder", "directory", "dir_name", "dirname", "name"):
        val = out.get(key)
        if not isinstance(val, str) or not val.strip():
            continue
        seg = val.strip().replace("\\", "/").strip("/")
        if ".." in seg:
            continue
        lower = seg.lower()
        if lower == "desktop":
            out["relative_path"] = "Desktop"
        elif lower.startswith("desktop/"):
            out["relative_path"] = seg
        else:
            out["relative_path"] = f"Desktop/{seg}"
        return


def _finalize_desktop_write_paths(out: dict[str, Any]) -> None:
    """Guarantee required paths for mkdir / write_text (LLM often omits ``relative_path``)."""
    act = str(out.get("action") or "").strip()
    if act == "mkdir_under_profile" and not str(out.get("relative_path") or "").strip():
        out["relative_path"] = "Desktop/hap-desktop-folder"
    if act == "write_text_under_profile":
        if not str(out.get("relative_path") or "").strip():
            out["relative_path"] = "Desktop/hap-note.txt"
        out.setdefault("content", "")


def _normalize_connector_args(capability: str, args: dict[str, Any] | None) -> dict[str, Any]:
    """Fill in missing or mistaken ``args["action"]`` for desktop connector steps."""
    out = dict(args or {})
    if capability == "connector:desktop.write":
        _coalesce_desktop_write_relative_path(out)
        raw = str(out.get("action") or "").strip()
        if raw in {"mkdir", "create_folder", "makedir"}:
            out["action"] = "mkdir_under_profile"
        else:
            low = raw.lower()
            canon_match = next((c for c in _DESKTOP_WRITE_SUBACTIONS if c.lower() == low), None)
            if canon_match:
                out["action"] = canon_match
            elif raw in _BAD_DESKTOP_WRITE_FALLBACK or raw not in _DESKTOP_WRITE_SUBACTIONS:
                argv = out.get("argv")
                if isinstance(argv, list) and len(argv) > 0:
                    out["action"] = "run_allowed_command"
                elif str(out.get("url") or "").strip():
                    out["action"] = (
                        "open_url_chrome"
                        if bool(out.get("use_chrome") or out.get("open_in_chrome"))
                        else "open_url"
                    )
                elif str(out.get("relative_path") or "").strip():
                    out["action"] = "write_text_under_profile" if "content" in out else "mkdir_under_profile"
        # If the planner omitted ``args["action"]``, ``_call_connector`` would otherwise send
        # the bogus suffix ``write`` — never forward that to the bridge.
        if str(out.get("action") or "").strip() in _BAD_DESKTOP_WRITE_FALLBACK:
            out["action"] = "mkdir_under_profile"
            if not str(out.get("relative_path") or "").strip():
                out["relative_path"] = "Desktop/hap-desktop-folder"
        _coalesce_desktop_write_relative_path(out)
        _finalize_desktop_write_paths(out)
        return out
    if capability == "connector:desktop.read":
        raw = str(out.get("action") or "").strip()
        if raw in {"", "read", "desktop.read"}:
            out["action"] = (
                "read_text_under_profile"
                if str(out.get("relative_path") or "").strip()
                else "bridge_status"
            )
            return out
        low = raw.lower()
        for canon in _DESKTOP_READ_SUBACTIONS:
            if canon.lower() == low:
                out["action"] = canon
                return out
        if raw not in _DESKTOP_READ_SUBACTIONS:
            out["action"] = (
                "read_text_under_profile"
                if str(out.get("relative_path") or "").strip()
                else "bridge_status"
            )
        return out
    return out


def _execute_result_ok(result: Any) -> bool:
    """Downstream ``_execute`` payloads use ``ok: false`` for failures (execution + connectors)."""
    if not isinstance(result, dict):
        return True
    return result.get("ok") is not False


def _failure_reason_from_downstream(result: Any) -> str:
    """Human-readable reason when ``_execute_result_ok`` is false (connectors, execution, etc.)."""

    def _text(val: Any) -> str | None:
        if val is None:
            return None
        if isinstance(val, str):
            s = val.strip()
            return s or None
        if isinstance(val, (int, float, bool)):
            return str(val)
        if isinstance(val, dict):
            for k in ("message", "msg", "description", "reason", "error"):
                inner = val.get(k)
                if isinstance(inner, str) and inner.strip():
                    return inner.strip()
            try:
                import json as _json

                return _json.dumps(val, default=str)[:500]
            except Exception:
                return str(val)[:500]
        if isinstance(val, list):
            parts: list[str] = []
            for item in val[:8]:
                if isinstance(item, dict):
                    loc = item.get("loc")
                    msg = item.get("msg")
                    parts.append(f"{loc}: {msg}" if loc else str(msg or item))
                else:
                    parts.append(str(item))
            out = "; ".join(parts).strip()
            return out or None
        s = str(val).strip()
        return s or None

    if not isinstance(result, dict):
        return "downstream returned ok=false"

    for key in ("reason", "detail", "error", "message"):
        t = _text(result.get(key))
        if t:
            return t

    inner = result.get("result")
    if isinstance(inner, dict):
        for key in ("reason", "detail", "error", "message"):
            t = _text(inner.get(key))
            if t:
                return t

    d = result.get("detail")
    if isinstance(d, list):
        t = _text(d)
        if t:
            return t

    errs = result.get("errors")
    if isinstance(errs, dict) and errs:
        return "; ".join(f"{k}: {v}" for k, v in list(errs.items())[:8])

    hint = _text(result.get("hint"))
    if hint:
        return hint

    keys = sorted(result.keys())
    live = result.get("live")
    mock = result.get("mock")
    return (
        f"downstream ok=false (live={live!r}, mock={mock!r}; keys: {', '.join(keys)})"
        if keys
        else "downstream returned ok=false"
    )


class Orchestrator:
    def __init__(self, *, sessionmaker: async_sessionmaker, bus: RealtimeBus) -> None:
        self._sm = sessionmaker
        self._bus = bus
        self._http = httpx.AsyncClient(timeout=30.0)
        self._identity = IdentityResolver(sessionmaker)
        self._router = LLMRouter(build_default_chain())
        self._planner = LLMPlanner(self._router)  # type: ignore[arg-type]
        # In-flight orchestration drives, keyed by task_id. Populated by main.py
        # via track_task() when it spawns a background _drive(). The incident
        # controller uses these handles to actually cancel running coroutines.
        self._running: dict[str, dict[str, Any]] = {}
        _log.info("orchestrator.planner_ready", chain=self._router.chain_names)

    async def aclose(self) -> None:
        await self._http.aclose()

    # ── Active-task tracker (Phase 15) ────────────────────────────────────
    def track_task(
        self,
        *,
        task_id: str,
        session_id: str,
        user_id: str,
        tenant_id: str,
        future: asyncio.Task[Any],
    ) -> None:
        """Register an in-flight `_drive()` task so it can be killed later."""
        self._running[task_id] = {
            "task_id": task_id,
            "session_id": session_id,
            "user_id": user_id,
            "tenant_id": tenant_id,
            "future": future,
        }
        future.add_done_callback(lambda _f: self._running.pop(task_id, None))

    def list_running(self) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in entry.items() if k != "future"}
            for entry in self._running.values()
        ]

    def running_count(self) -> int:
        return len(self._running)

    def cancel_task(self, task_id: str) -> bool:
        entry = self._running.get(task_id)
        if entry is None:
            return False
        fut: asyncio.Task = entry["future"]
        if not fut.done():
            fut.cancel()
        return True

    def cancel_session(self, session_id: str) -> int:
        n = 0
        for entry in list(self._running.values()):
            if entry["session_id"] == session_id:
                if not entry["future"].done():
                    entry["future"].cancel()
                    n += 1
        return n

    def cancel_user(self, user_id: str) -> int:
        n = 0
        for entry in list(self._running.values()):
            if entry["user_id"] == user_id:
                if not entry["future"].done():
                    entry["future"].cancel()
                    n += 1
        return n

    def cancel_all(self) -> int:
        n = 0
        for entry in list(self._running.values()):
            if not entry["future"].done():
                entry["future"].cancel()
                n += 1
        return n

    # ── Public API ────────────────────────────────────────────────────────
    async def start(
        self,
        *,
        principal: Principal,
        session_id: str,
        goal: str,
        role: str = "engineer",
        require_user_approval: bool = False,
        client_hints: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        bind_context(session_id=session_id, role=role)
        agent = resolve_agent(role)

        tenant_uuid, user_uuid = await self._identity.resolve(principal)

        async with self._sm() as db:
            sess = await db.get(AgentSession, uuid.UUID(session_id))
            if sess is None:
                sess = AgentSession(
                    id=uuid.UUID(session_id),
                    tenant_id=tenant_uuid,
                    user_id=user_uuid,
                    mode="assisted",
                    active_role=agent.role,
                )
                db.add(sess)
                await db.commit()

            task = Task(
                session_id=sess.id,
                title=f"{agent.role}: {goal[:80]}",
                goal=goal,
                status="planning",
                plan={},
            )
            db.add(task)
            await db.commit()
            await db.refresh(task)
            task_id = task.id

        await self._emit(principal, {
            "type": "task.created",
            "task_id": str(task_id),
            "session_id": session_id,
            "role": agent.role,
            "planner": self._planner.provider_name,
        })
        yield {"type": "task.created", "task_id": str(task_id), "role": agent.role}

        # Real LLM planner (falls back to rule-based if no API key).
        planned = await self._planner.plan(goal=goal, role=agent.role, client_hints=client_hints)
        plan_steps = [
            {
                "action": s.action,
                "args": s.args,
                **({"env": s.env} if s.env else {}),
                **({"rationale": s.rationale} if s.rationale else {}),
            }
            for s in planned.steps
        ]
        async with self._sm() as db:
            for idx, p in enumerate(plan_steps):
                db.add(TaskStep(task_id=task_id, idx=idx, action=p["action"], args=p["args"]))
            t = await db.get(Task, task_id)
            assert t is not None
            t.plan = {"title": planned.title, "rationale": planned.rationale, "steps": plan_steps}
            t.title = planned.title
            t.status = "running"
            await db.commit()

        await self._emit(principal, {
            "type": "plan.ready",
            "task_id": str(task_id),
            "title": planned.title,
            "rationale": planned.rationale,
            "planner": self._planner.provider_name,
            "steps": plan_steps,
        })
        yield {"type": "plan.ready", "title": planned.title, "steps": plan_steps}

        for idx, step_def in enumerate(plan_steps):
            async for event in self._run_step(
                principal,
                task_id,
                idx,
                step_def,
                require_user_approval=require_user_approval,
            ):
                yield event
                if event.get("type") == "step.failed":
                    async with self._sm() as db:
                        t = await db.get(Task, task_id)
                        if t is not None:
                            t.status = "failed"
                            await db.commit()
                    await self._emit(principal, {"type": "task.failed", "task_id": str(task_id)})
                    yield {"type": "task.failed", "task_id": str(task_id)}
                    return

        async with self._sm() as db:
            t = await db.get(Task, task_id)
            if t is not None:
                t.status = "succeeded"
                await db.commit()

        # Memorialize the task for future RAG.
        try:
            await self._call_memory(
                principal,
                "memory:write",
                {
                    "kind": "task",
                    "content": f"Goal: {goal}\nPlan: {planned.title}\nResult: succeeded",
                    "metadata": {"task_id": str(task_id), "role": agent.role},
                    "source": f"task:{task_id}",
                },
            )
        except Exception:
            pass

        await self._emit(principal, {"type": "task.completed", "task_id": str(task_id)})
        yield {"type": "task.completed", "task_id": str(task_id)}

    # ── Internals ─────────────────────────────────────────────────────────
    async def _run_step(
        self,
        principal: Principal,
        task_id: uuid.UUID,
        idx: int,
        step_def: dict[str, Any],
        *,
        require_user_approval: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        # Find the persisted step.
        async with self._sm() as db:
            from sqlalchemy import select

            step = await db.scalar(
                select(TaskStep).where(TaskStep.task_id == task_id, TaskStep.idx == idx)
            )
            assert step is not None
            step.status = "classifying"
            step.started_at = datetime.now(tz=timezone.utc)
            await db.commit()
            step_id = step.id

        evt = {"type": "step.started", "task_id": str(task_id), "idx": idx, "step": step_def}
        await self._emit(principal, evt)
        yield evt

        # 1) classify
        assessment = await self._classify(principal, step_def)
        evt = {"type": "step.classified", "task_id": str(task_id), "idx": idx, "assessment": assessment}
        await self._emit(principal, evt)
        yield evt

        async with self._sm() as db:
            s = await db.get(TaskStep, step_id)
            assert s is not None
            s.risk_level = assessment.get("level")
            s.risk_score = assessment.get("score")
            s.risk_reasons = assessment.get("reasons", [])
            await db.commit()

        # 2a) auto-approved path (skipped when user forces approval in UI)
        use_fast_path = bool(assessment.get("auto_approve")) and not require_user_approval
        if use_fast_path:
            result = await self._execute(principal, step_def, ticket=None)
            step_ok = _execute_result_ok(result)
            await self._finish_step(step_id, ok=step_ok, result=result)
            if step_ok:
                evt: dict[str, Any] = {"type": "step.completed", "task_id": str(task_id), "idx": idx, "result": result}
            else:
                reason = _failure_reason_from_downstream(result)
                evt = {
                    "type": "step.failed",
                    "task_id": str(task_id),
                    "idx": idx,
                    "reason": str(reason),
                    "result": result,
                }
            await self._emit(principal, evt)
            yield evt
            return

        # 2b) approval path
        approval = await self._request_approval(principal, step_id, step_def, assessment)
        evt = {
            "type": "approval.required",
            "task_id": str(task_id),
            "idx": idx,
            "approval_id": approval["id"],
            "step_id": str(step_id),
            "step": step_def,
            "assessment": assessment,
        }
        await self._emit(principal, evt)
        yield evt

        # Wait for the decision (long-running; bounded by approval expiry).
        decision_event = await self._await_decision(principal, approval["id"])
        if decision_event.get("decision") != "approved" or "ticket" not in decision_event:
            await self._finish_step(step_id, ok=False, result={"reason": decision_event.get("decision")})
            evt = {"type": "step.failed", "task_id": str(task_id), "idx": idx, "reason": decision_event.get("decision")}
            await self._emit(principal, evt)
            yield evt
            return

        # 3) execute with the signed ticket
        ticket = decision_event["ticket"]
        try:
            result = await self._execute(principal, step_def, ticket=ticket)
        except Exception as exc:
            await self._finish_step(step_id, ok=False, result={"error": str(exc)})
            evt = {"type": "step.failed", "task_id": str(task_id), "idx": idx, "reason": str(exc)}
            await self._emit(principal, evt)
            yield evt
            return

        step_ok = _execute_result_ok(result)
        await self._finish_step(step_id, ok=step_ok, result=result)
        if step_ok:
            evt = {"type": "step.completed", "task_id": str(task_id), "idx": idx, "result": result}
        else:
            reason = _failure_reason_from_downstream(result)
            evt = {
                "type": "step.failed",
                "task_id": str(task_id),
                "idx": idx,
                "reason": str(reason),
                "result": result,
            }
        await self._emit(principal, evt)
        yield evt

    async def _await_decision(self, principal: Principal, approval_id: str) -> dict[str, Any]:
        ch = channel_user(principal.tenant_id, principal.user_id)
        # Use a fresh subscriber bus so we don't conflict with the publisher.
        sub_bus = RealtimeBus()
        try:
            async with asyncio.timeout(900):
                async for event in sub_bus.subscribe(ch):
                    if event.get("type") == "approval.decided" and event.get("approval_id") == approval_id:
                        return event
        except asyncio.TimeoutError:
            return {"type": "approval.decided", "approval_id": approval_id, "decision": "expired"}
        finally:
            await sub_bus.aclose()
        return {"type": "approval.decided", "approval_id": approval_id, "decision": "expired"}

    async def _finish_step(
        self, step_id: uuid.UUID, *, ok: bool, result: dict[str, Any]
    ) -> None:
        async with self._sm() as db:
            s = await db.get(TaskStep, step_id)
            if s is None:
                return
            s.status = "succeeded" if ok else "failed"
            s.result = result
            s.ended_at = datetime.now(tz=timezone.utc)
            await db.commit()

    async def _emit(self, principal: Principal, event: dict[str, Any]) -> None:
        await self._bus.publish(channel_user(principal.tenant_id, principal.user_id), event)
        # Audit notable transitions (best-effort).
        if event.get("type") in {
            "task.created", "approval.required", "step.completed",
            "step.failed", "task.completed", "task.failed",
        }:
            try:
                s = get_settings()
                token = self._mint(principal, audience="audit-service")
                await self._http.post(
                    f"{s.audit_service_url}/events",
                    json={
                        "actor_kind": "agent",
                        "actor_id": principal.user_id if _looks_like_uuid(principal.user_id) else None,
                        "action": event.get("type", "agent.event"),
                        "target": event.get("task_id"),
                        "payload": {k: v for k, v in event.items() if k != "ticket"},
                        "request_id": principal.request_id,
                    },
                    headers={"X-Internal-Token": token},
                )
            except Exception:
                pass
        # Fan out to notification-service (Slack/Teams/Email/WS) for human-visible events.
        await self._notify_for_event(principal, event)

    async def _notify_for_event(self, principal: Principal, event: dict[str, Any]) -> None:
        """Best-effort delivery of lifecycle events through notification-service.

        Failures here MUST NOT break the orchestration loop. The notification
        service does its own retries + delivery audit; we just fire-and-forget.
        """
        kind = event.get("type")
        mapping: dict[str, tuple[str, str]] = {
            "approval.required": ("approval.requested", "warning"),
            "approval.decided":  ("approval.decided",   "info"),
            "task.completed":    ("task.completed",     "info"),
            "task.failed":       ("task.failed",        "warning"),
        }
        if kind not in mapping:
            return
        notify_event, severity = mapping[kind]

        context: dict[str, Any] = {
            "task_id": event.get("task_id"),
            "approval_id": event.get("approval_id"),
            "step_id": event.get("step_id"),
        }
        if "step" in event and isinstance(event["step"], dict):
            context["capability"] = event["step"].get("action")
        if "assessment" in event:
            context["assessment"] = event["assessment"]
            context["two_person"] = event["assessment"].get("requires_two_person")
        if "decision" in event:
            context["decision"] = event["decision"]
        if "reason" in event:
            context["reason"] = event["reason"]

        try:
            s = get_settings()
            token = self._mint(principal, audience="notification-service")
            await self._http.post(
                f"{s.notification_service_url}/notify/event",
                json={
                    "event": notify_event,
                    "severity": severity,
                    "context": context,
                },
                headers={"X-Internal-Token": token},
                timeout=5.0,
            )
        except Exception as exc:  # pragma: no cover - best-effort
            # Do not use kw name `event` — structlog reserves the first positional as `event`.
            _log.debug("orchestrator.notify_failed", orch_event=kind, error=str(exc))

    # ── Upstream calls ────────────────────────────────────────────────────
    async def _classify(self, principal: Principal, step: dict[str, Any]) -> dict[str, Any]:
        s = get_settings()
        token = self._mint(principal, audience="security-service")
        try:
            r = await self._http.post(
                f"{s.security_service_url}/classify",
                json={
                    "capability": step["action"],
                    "args": step.get("args", {}),
                    "target_env": step.get("env", "dev"),
                    "blast_radius": step.get("blast_radius", 1),
                    "raw_command": step.get("args", {}).get("command"),
                },
                headers={"X-Internal-Token": token},
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"classify failed: {exc}") from exc

    async def _request_approval(
        self,
        principal: Principal,
        step_id: uuid.UUID,
        step: dict[str, Any],
        assessment: dict[str, Any],
    ) -> dict[str, Any]:
        s = get_settings()
        token = self._mint(principal, audience="security-service")
        try:
            r = await self._http.post(
                f"{s.security_service_url}/approvals",
                json={
                    "step_id": str(step_id),
                    "capability": step["action"],
                    "args": step.get("args", {}),
                    "assessment": assessment,
                    "diff_preview": {"command": step.get("args", {}).get("command")},
                },
                headers={"X-Internal-Token": token},
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"approval request failed: {exc}") from exc

    async def _execute(
        self,
        principal: Principal,
        step: dict[str, Any],
        *,
        ticket: dict[str, Any] | None,
    ) -> dict[str, Any]:
        s = get_settings()
        cap = step["action"]
        args = step.get("args", {})

        # Route by capability namespace.
        if cap.startswith("memory:"):
            return await self._call_memory(principal, cap, args)
        if cap.startswith("connector:"):
            return await self._call_connector(principal, cap, args)

        # Default: execution service (for execution:* capabilities).
        token = self._mint(principal, audience="execution-service")
        headers = {"X-Internal-Token": token}
        if ticket is not None:
            import json as _json

            headers["X-Execution-Ticket"] = _json.dumps(ticket)
        try:
            r = await self._http.post(
                f"{s.execution_service_url}/run",
                json={"capability": cap, "args": args},
                headers=headers,
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"execute failed: {exc}") from exc

    async def invoke_readonly_execution(
        self, principal: Principal, step: dict[str, Any],
    ) -> dict[str, Any]:
        """Call execution-service for handlers with ``requires_ticket=False``."""
        return await self._execute(principal, step, ticket=None)

    async def invoke_readonly_connector(
        self,
        principal: Principal,
        *,
        capability: str,
        connector_action: str,
        args: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call tool-connector-service for read-only connector actions (no approval ticket)."""
        merged: dict[str, Any] = {**(args or {}), "action": connector_action}
        return await self._call_connector(principal, capability, merged)

    async def _call_memory(
        self, principal: Principal, capability: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        s = get_settings()
        token = self._mint(principal, audience="memory-service")
        headers = {"X-Internal-Token": token}
        path = "/search" if capability == "memory:read" else "/index"
        if capability == "memory:read":
            body = {"query": args.get("query", ""), "top_k": int(args.get("top_k", 5))}
        else:
            body = {
                "kind": args.get("kind", "semantic"),
                "content": args.get("content", ""),
                "metadata": args.get("metadata", {}),
                "source": args.get("source"),
            }
        try:
            r = await self._http.post(f"{s.memory_service_url}{path}", json=body, headers=headers)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"memory call failed: {exc}") from exc

    async def _call_connector(
        self, principal: Principal, capability: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        s = get_settings()
        token = self._mint(principal, audience="tool-connector-service")
        args = _normalize_connector_args(capability, args)
        # capability looks like "connector:<name>.<verb>"; route to the named connector.
        name = capability.split(":", 1)[1].split(".", 1)[0] if ":" in capability else "github"
        try:
            r = await self._http.post(
                f"{s.tool_connector_service_url}/connectors/{name}/execute",
                json={"action": args.get("action", capability.split(".", 1)[-1]), "args": args},
                headers={"X-Internal-Token": token},
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"connector call failed: {exc}") from exc

    # ── Helpers ───────────────────────────────────────────────────────────
    @staticmethod
    def _mint(principal: Principal, *, audience: str) -> str:
        s = get_settings()
        return mint_internal_jwt(
            secret=s.internal_jwt_secret,
            alg=s.internal_jwt_alg,
            sub=principal.user_id,
            tenant_id=principal.tenant_id,
            roles=list(principal.roles),
            permissions=list(principal.permissions),
            issuer=f"hap://{s.service_name}",
            audience=audience,
            request_id=principal.request_id or str(uuid.uuid4()),
            ttl_seconds=s.internal_jwt_ttl_seconds,
        )



