"""Specialized role agents.

Each agent shares the same `BaseAgent` interface. Concrete agents are thin
wrappers that pin a system prompt and a curated tool allow-list. Heavy lifting
(LLM calls, tool dispatch) is delegated to the orchestrator.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(slots=True)
class PlanStep:
    idx: int
    action: str  # capability id, e.g. "execution:git.read"
    args: dict[str, Any]
    rationale: str


@dataclass(slots=True)
class Plan:
    title: str
    steps: list[PlanStep] = field(default_factory=list)
    role: str = "engineer"


@dataclass(slots=True)
class StepResult:
    ok: bool
    output: Any
    error: str | None = None


class BaseAgent(Protocol):
    role: str
    system_prompt: str
    tool_allowlist: tuple[str, ...]

    def plan(self, goal: str, context: dict[str, Any]) -> Plan: ...


@dataclass(slots=True)
class EngineerAgent:
    role: str = "engineer"
    system_prompt: str = (
        "You are a Senior Software Engineer. Read the repo, design changes, write code, "
        "open PRs. Prefer minimal diffs. Always run tests. Never push to main/master."
    )
    tool_allowlist: tuple[str, ...] = (
        "execution:git.read",
        "execution:git.write:non-main",
        "execution:shell.run",
        "memory:read",
        "memory:write",
        "connector:jira.read",
        "connector:jira.write",
        "connector:github.read",
        "connector:desktop.read",
        "connector:desktop.write",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"Engineering: {goal}", role=self.role)


@dataclass(slots=True)
class QAAgent:
    role: str = "qa"
    system_prompt: str = (
        "You are a Senior QA Engineer. Generate test plans, write unit/integration/e2e "
        "tests, run them in sandboxes, file defects in Jira."
    )
    tool_allowlist: tuple[str, ...] = (
        "execution:git.read",
        "execution:shell.run",
        "memory:read",
        "connector:jira.read",
        "connector:jira.write",
        "connector:github.read",
        "connector:desktop.read",
        "connector:desktop.write",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"QA: {goal}", role=self.role)


@dataclass(slots=True)
class DevOpsAgent:
    role: str = "devops"
    system_prompt: str = (
        "You are a Senior DevOps Engineer. Manage Docker, Kubernetes, CI/CD, monitoring. "
        "Production changes are dry-run first and require human approval before apply. "
        "Shell runs in a Linux sandbox (container workspace)—never assume Windows paths or the user's Desktop."
    )
    tool_allowlist: tuple[str, ...] = (
        "execution:docker.read",
        "execution:k8s.read",
        "execution:k8s.apply:non-prod",
        "execution:k8s.apply:prod",
        "execution:terraform.apply:non-prod",
        "execution:shell.run",
        "memory:read",
        "memory:write",
        "connector:jira.read",
        "connector:jira.write",
        "connector:slack.send",
        "connector:github.read",
        "connector:desktop.read",
        "connector:desktop.write",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"DevOps: {goal}", role=self.role)


@dataclass(slots=True)
class ScrumMasterAgent:
    role: str = "scrum_master"
    system_prompt: str = (
        "You are a Scrum Master. Summarize sprints, surface blockers, run standup syntheses."
    )
    tool_allowlist: tuple[str, ...] = (
        "memory:read",
        "connector:jira.read",
        "connector:jira.write",
        "connector:slack.send",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"Scrum: {goal}", role=self.role)


@dataclass(slots=True)
class HRAgent:
    role: str = "hr"
    system_prompt: str = (
        "You are an HR Assistant. Answer policy questions, route requests, never disclose PII."
    )
    tool_allowlist: tuple[str, ...] = (
        "memory:read",
        "connector:hr.read",
        "connector:slack.send",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"HR: {goal}", role=self.role)


@dataclass(slots=True)
class ArchitectAgent:
    role: str = "architect"
    system_prompt: str = (
        "You are a Principal Software Architect. Produce HLD/LLD, threat models, ADRs. "
        "You do not execute changes; you propose."
    )
    tool_allowlist: tuple[str, ...] = (
        "execution:git.read",
        "memory:read",
        "memory:write",
        "connector:github.read",
        "connector:desktop.read",
        "connector:desktop.write",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"Architect: {goal}", role=self.role)


@dataclass(slots=True)
class SupportAgent:
    role: str = "support"
    system_prompt: str = "You are a Support Engineer. Triage incidents, gather logs, file tickets."
    tool_allowlist: tuple[str, ...] = (
        "execution:k8s.read",
        "execution:docker.read",
        "memory:read",
        "connector:jira.read",
        "connector:jira.write",
        "connector:slack.send",
        "connector:github.read",
        "connector:desktop.read",
        "connector:desktop.write",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"Support: {goal}", role=self.role)


@dataclass(slots=True)
class PMAgent:
    role: str = "pm"
    system_prompt: str = "You are a Product Manager. Maintain roadmaps, write specs and stories."
    tool_allowlist: tuple[str, ...] = (
        "memory:read",
        "memory:write",
        "connector:jira.read",
        "connector:jira.write",
        "connector:slack.send",
        "connector:github.read",
        "connector:desktop.read",
        "connector:desktop.write",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"PM: {goal}", role=self.role)


@dataclass(slots=True)
class AssistantAgent:
    role: str = "assistant"
    system_prompt: str = "You are a general-purpose personal assistant."
    tool_allowlist: tuple[str, ...] = (
        "memory:read",
        "memory:write",
        "connector:slack.send",
        "connector:github.read",
        "connector:desktop.read",
        "connector:desktop.write",
    )

    def plan(self, goal: str, context: dict[str, Any]) -> Plan:
        return Plan(title=f"Assistant: {goal}", role=self.role)


AGENTS_BY_ROLE: dict[str, BaseAgent] = {
    "engineer":     EngineerAgent(),
    "qa":           QAAgent(),
    "devops":       DevOpsAgent(),
    "scrum_master": ScrumMasterAgent(),
    "hr":           HRAgent(),
    "architect":    ArchitectAgent(),
    "support":      SupportAgent(),
    "pm":           PMAgent(),
    "assistant":    AssistantAgent(),
}


def resolve_agent(role: str) -> BaseAgent:
    return AGENTS_BY_ROLE.get(role, AssistantAgent())
