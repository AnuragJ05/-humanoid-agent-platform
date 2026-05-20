"""Pre-built demo scenarios.

Each scenario is a small recipe the agent runs end-to-end. They exercise a
specific code path so a non-technical viewer can experience every feature
without typing anything.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Scenario:
    id: str
    title: str
    role: str
    goal: str
    description: str
    expected: list[str]


SCENARIOS: list[Scenario] = [
    Scenario(
        id="sprint-summary",
        title="Sprint summary (auto-execute, voice narration)",
        role="scrum_master",
        goal="Summarize current sprint blockers from Jira",
        description="Read-only flow. Auto-classifies as safe, executes without approvals, avatar narrates the result.",
        expected=["task.created", "plan.ready", "step.completed", "task.completed"],
    ),
    Scenario(
        id="risky-deploy",
        title="Risky deploy to staging (single approval)",
        role="devops",
        goal="Deploy the payments-svc canary to staging",
        description="Plan includes a non-prod apply step that triggers the approval modal. Single approver required.",
        expected=["plan.ready", "approval.requested", "approval.decided", "task.completed"],
    ),
    Scenario(
        id="prod-kill",
        title="Prod pod deletion (TWO-person approval)",
        role="devops",
        goal="Delete the failing pod in prod payments-svc and redeploy",
        description="Touches prod + delete → policy escalates to two-person. Switch user (top bar) and co-sign.",
        expected=["approval.requested", "approval.decided"],
    ),
    Scenario(
        id="memory-recall",
        title="Memory recall (RAG)",
        role="engineer",
        goal="What do you know about payments-svc retry behavior?",
        description="Performs vector search against pgvector. After running 'sprint-summary' once, this returns the indexed task memory.",
        expected=["plan.ready", "step.completed"],
    ),
    Scenario(
        id="connector-live",
        title="Connector smoke test (GitHub)",
        role="engineer",
        goal="List the open pull requests in our payments repo",
        description="Routes to tool-connector → GitHub adapter. Live if GITHUB_TOKEN set, else realistic mock.",
        expected=["plan.ready", "step.completed"],
    ),
    Scenario(
        id="incident-rca",
        title="Incident RCA",
        role="support",
        goal="Investigate spike in 5xx on orders-api over the last hour and propose a root cause",
        description="Multi-step plan: read events, fetch logs, write a memorialized RCA.",
        expected=["plan.ready", "step.completed", "task.completed"],
    ),
]


def by_id(scenario_id: str) -> Scenario | None:
    return next((s for s in SCENARIOS if s.id == scenario_id), None)
