"""LangGraph state machine driving the agent loop.

  intake → router → planner → step_executor → critic → summarizer
                                ▲
                                │ (loop until plan exhausted or aborted)
                                ▼
                        awaiting_approval

The graph is intentionally small and deterministic; LLM-heavy reasoning lives
inside individual nodes which are unit-testable in isolation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

NodeName = Literal[
    "intake",
    "router",
    "planner",
    "step_executor",
    "awaiting_approval",
    "critic",
    "summarizer",
    "done",
    "failed",
]


@dataclass
class GraphState:
    session_id: str
    task_id: str | None = None
    goal: str = ""
    role: str = "engineer"
    plan: list[dict[str, Any]] = field(default_factory=list)
    cursor: int = 0
    last_result: dict[str, Any] | None = None
    awaiting_approval_for_step: int | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    summary: str | None = None
    failure: str | None = None


def next_node(state: GraphState) -> NodeName:
    if state.failure:
        return "failed"
    if state.summary is not None:
        return "done"
    if state.awaiting_approval_for_step is not None:
        return "awaiting_approval"
    if not state.role:
        return "router"
    if not state.plan:
        return "planner"
    if state.cursor < len(state.plan):
        return "step_executor"
    return "summarizer"
