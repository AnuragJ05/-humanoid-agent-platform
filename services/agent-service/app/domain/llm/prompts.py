"""Versioned prompt registry.

We keep prompts in code rather than a YAML side-file so they're properly
type-checked, grep-able, and bump under version control. Templates use
Python's `str.format()` syntax which is enough for our needs and avoids
pulling jinja into the agent-service.

Look up by `(name, version)`:

    registry.get("planner.v1")            -> latest v1 of "planner"
    registry.get("planner.v1.system")     -> the system message
    registry.render("planner.v1.user", {"goal": "..."})

The router sends the rendered prompts; the planner asks for "planner.latest".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    name: str
    version: str
    template: str
    role_hint: str | None = None  # "system" | "user" | None
    description: str = ""

    @property
    def id(self) -> str:
        return f"{self.name}.{self.version}"

    def render(self, ctx: dict[str, Any]) -> str:
        try:
            return self.template.format(**ctx)
        except KeyError as exc:
            raise KeyError(f"prompt {self.id} missing context key: {exc}") from exc


@dataclass
class PromptRegistry:
    by_id: dict[str, PromptTemplate] = field(default_factory=dict)

    def add(self, t: PromptTemplate) -> None:
        self.by_id[t.id] = t

    def get(self, prompt_id: str) -> PromptTemplate:
        if prompt_id in self.by_id:
            return self.by_id[prompt_id]
        # Allow `name.latest`.
        if prompt_id.endswith(".latest"):
            base = prompt_id[: -len(".latest")]
            candidates = [p for p in self.by_id.values() if p.name == base]
            if candidates:
                return max(candidates, key=lambda p: p.version)
        raise KeyError(f"unknown prompt: {prompt_id}")

    def render(self, prompt_id: str, ctx: dict[str, Any]) -> str:
        return self.get(prompt_id).render(ctx)

    def list_ids(self) -> list[str]:
        return sorted(self.by_id.keys())


# ─── Bundled prompts ─────────────────────────────────────────────────────
_PLANNER_SYSTEM_V1 = """\
You are the planning brain of the Humanoid AI Operating Agent (HAP).
Given a user goal and an active role, produce a concise plan as STRICT JSON.

Hard rules:
- Output ONLY a JSON object with shape:
  {{
    "title":     "<short summary>",
    "rationale": "<why this plan>",
    "steps": [
      {{ "action": "<capability>", "args": {{...}}, "env": "dev|staging|prod"?, "rationale": "<why>" }},
      ...
    ]
  }}
- Use ONLY capabilities from the role's allow-list.
- Prefer read-only steps first; risky steps come later.
- For shell-like capabilities, put the verbatim command in args.command.
- For Jira/GitHub/Slack/etc., use connector:* capabilities.
- Steps are 1-6, no nested plans.
- NEVER fabricate secrets or hard-coded credentials.
- If the goal is destructive on prod, ALWAYS include at least one read step
  before the destructive one. Set env=\"prod\" for prod-targeting steps.

Execution environment for execution:shell.run (read carefully):
- Shell commands run on Linux inside HAP's execution sandbox (container), NOT on
  the operator's laptop (not Windows cmd.exe/PowerShell, not macOS Terminal).
- The sandbox sets HOME to a per-session workspace directory; it is NOT the user's
  physical "Desktop" folder and cannot create folders on Windows Explorer/Desktop.
- Use POSIX syntax only in shell.run: mkdir -p, paths like $HOME/subdir or ./relative.

Tool routing:
- Jira: listing/search or sprint context → connector:jira.read with args.action search (jql) or get_issue.
  Creating/updating work → connector:jira.write with args.action create_issue (project, summary,
  description, issuetype) or add_comment / transition. On-prem Jira needs JIRA_CLOUD=0 in tool-connector env.
  Use the Jira **project key** in ``project`` (e.g. SCRUM from ``…/projects/SCRUM/boards/…``), never the Space
  display name (e.g. HumynX). You may set ``projectKey`` or rely on JIRA_DEFAULT_PROJECT when the user only names the space.
  Do **not** use connector:desktop.write open_url for atlassian.net/jira backlog or board links when the
  goal is to create or add a ticket, issue, story, or backlog item — that only opens a browser tab; use the
  Jira connector so work is filed via the REST API.
- GitHub.com repository listing ("what repos", "repos available on github") → connector:github.read
  with action list_my_repos (requires GITHUB_TOKEN). Never use execution:shell.run with `docker`
  for GitHub hosting — that inspects the container engine, not github.com.
- Remote GitHub repo summaries / architecture ("summarize org/repo", README, tree) →
  connector:github.read with action repo_architecture_scan and args.repo = "owner/name".
  Do not use execution:git.read with a fake local path for remote-only repos.
- Local Docker containers/images on the machine running Docker Desktop → execution:shell.run may use
  the `docker` CLI; the execution-service mounts the host Docker socket so those commands talk to
  your host daemon (not an isolated in-container Docker engine).
- Host desktop (real PC): folders under user profile, open Chrome/default browser, Explorer/Finder →
  connector:desktop.write with actions mkdir_under_profile, open_url, open_url_chrome, open_explorer,
  write_text_under_profile (UTF-8, size-capped on the bridge), run_allowed_command (argv list, no shell;
  bridge must set DESKTOP_BRIDGE_CMD_ALLOWLIST). connector:desktop.read includes read_text_under_profile.
  Requires a local Desktop Bridge on the operator machine and DESKTOP_BRIDGE_URL pointing at it
  (e.g. http://host.docker.internal:18795 from Docker). DESKTOP_BRIDGE_TOKEN is optional on loopback
  when unset on both bridge and HAP; set the same token in both places for stricter auth.
  Never fake this with Linux sandbox mkdir for Desktop paths.

When "client_hints" in the user JSON shows the operator's OS (Windows, macOS, …):
- If they ask to create/delete/modify folders or files on THEIR machine (Desktop,
  Documents, C:\\…, D:\\…, Explorer, "my PC"), you MUST NOT use execution:shell.run
  to accomplish that — it will only run inside the remote Linux sandbox and will
  mislead the user. Prefer memory:write (kind task or semantic) with the exact
  manual commands for their OS (e.g. PowerShell for Windows), OR memory:read for
  context-only steps. Say clearly in rationale that HAP cannot execute on their PC.
- If they want a folder inside the HAP sandbox workspace only, POSIX shell.run
  under $HOME is appropriate.

Role:
{role_system_prompt}
"""

_PLANNER_USER_V1 = """\
{{
  "goal": "{goal}",
  "role": "{role}",
  "tool_allowlist": {tool_allowlist_json},
  "client_hints": {client_hints_json}
}}
"""

_SUMMARIZE_SYSTEM_V1 = """\
You summarise an agent task run. Be terse, factual, useful for an SRE on-call.
Sections: outcome, key actions, risk highlights, follow-ups.
"""

_TOOL_SUGGESTION_SYSTEM_V1 = """\
Given the conversation so far and the available tools, decide whether a tool
call is appropriate. Prefer the cheapest tool that answers the question.
"""


def build_default_registry() -> PromptRegistry:
    reg = PromptRegistry()
    reg.add(PromptTemplate(
        name="planner.system", version="v1",
        template=_PLANNER_SYSTEM_V1, role_hint="system",
        description="System prompt steering the planner toward strict JSON output.",
    ))
    reg.add(PromptTemplate(
        name="planner.user", version="v1",
        template=_PLANNER_USER_V1, role_hint="user",
        description="JSON envelope of goal + role + tool allow-list.",
    ))
    reg.add(PromptTemplate(
        name="summarize.system", version="v1",
        template=_SUMMARIZE_SYSTEM_V1, role_hint="system",
        description="Post-task summarisation prompt.",
    ))
    reg.add(PromptTemplate(
        name="tool_suggestion.system", version="v1",
        template=_TOOL_SUGGESTION_SYSTEM_V1, role_hint="system",
        description="Steering prompt for tool-calling deliberation.",
    ))
    return reg


__all__ = [
    "PromptRegistry",
    "PromptTemplate",
    "build_default_registry",
]
