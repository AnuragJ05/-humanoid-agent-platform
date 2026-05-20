"""LLM-driven planner.

Asks the active provider for a JSON plan that conforms to PlannedPlan, validates
it, and falls back to the deterministic rule-based plan on any failure.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app.domain.agents import resolve_agent
from app.domain.llm.prompts import PromptRegistry, build_default_registry
from app.domain.llm.providers import BaseLLMProvider, LLMMessage, RuleBasedFallbackProvider


def _get_logger(name: str):
    try:
        from hap_shared.logging import get_logger as _gl  # type: ignore[import-not-found]

        return _gl(name)
    except Exception:
        import logging

        return logging.getLogger(name)


_log = _get_logger("hap.agent.planner")


class PlanStep(BaseModel):
    action: str
    args: dict[str, Any] = Field(default_factory=dict)
    env: str | None = None
    rationale: str | None = None
    blast_radius: int | None = None


class PlannedPlan(BaseModel):
    title: str
    rationale: str | None = None
    steps: list[PlanStep] = Field(min_length=1, max_length=8)


class LLMPlanner:
    def __init__(
        self,
        provider: BaseLLMProvider,
        *,
        prompts: PromptRegistry | None = None,
    ) -> None:
        self._provider = provider
        self._fallback = RuleBasedFallbackProvider()
        self._prompts = prompts or build_default_registry()

    @property
    def provider_name(self) -> str:
        return getattr(self._provider, "name", "unknown")

    async def plan(
        self,
        *,
        goal: str,
        role: str,
        client_hints: dict[str, Any] | None = None,
    ) -> PlannedPlan:
        agent = resolve_agent(role)
        system_prompt = self._prompts.render(
            "planner.system.latest",
            {"role_system_prompt": agent.system_prompt},
        )
        hints_json = json.dumps(client_hints) if client_hints is not None else "null"
        user_payload = self._prompts.render(
            "planner.user.latest",
            {
                "goal": goal,
                "role": role,
                "tool_allowlist_json": json.dumps(list(agent.tool_allowlist)),
                "client_hints_json": hints_json,
            },
        )
        messages = [
            LLMMessage(role="system", content=system_prompt),
            LLMMessage(role="user", content=user_payload),
        ]
        try:
            raw = await self._provider.complete(messages, json_mode=True)
        except Exception as exc:
            _log.warning("planner.provider_failed", provider=self.provider_name, error=str(exc))
            raw = await self._fallback.complete(messages, json_mode=True)

        plan = _parse(raw)
        if plan is None:
            _log.warning("planner.parse_failed_fallback", provider=self.provider_name)
            raw = await self._fallback.complete(messages, json_mode=True)
            plan = _parse(raw)
        if plan is None:
            raise RuntimeError("Both primary and fallback planners returned invalid JSON")

        return _enforce_allowlist(plan, allowed=set(agent.tool_allowlist))


def _parse(raw: str) -> PlannedPlan | None:
    """Best-effort extraction of a JSON object from raw LLM output."""
    candidates = [raw, raw.strip()]
    s = raw.find("{")
    e = raw.rfind("}")
    if s != -1 and e != -1 and e > s:
        candidates.append(raw[s : e + 1])

    for c in candidates:
        try:
            data = json.loads(c)
            return PlannedPlan(**data)
        except (json.JSONDecodeError, ValidationError, TypeError):
            continue
    return None


def _enforce_allowlist(plan: PlannedPlan, *, allowed: set[str]) -> PlannedPlan:
    """Drop steps whose capability isn't in the role's allow-list (defense in depth)."""
    if not allowed:
        return plan
    safe_steps = [s for s in plan.steps if s.action in allowed]
    if not safe_steps:
        # Replace with a single safe read so the agent still does *something*.
        safe_steps = [PlanStep(action="memory:read", args={"query": plan.title})]
    plan.steps = safe_steps
    return plan
