"""HumynX Chat — optional live read-only snapshots before `/llm/stream`."""

from __future__ import annotations

import json
from typing import Any

from hap_shared.security.principal import Principal

from app.application.orchestrator import Orchestrator
from app.domain.llm import LLMMessage
from app.domain.llm.providers import _extract_github_repo_slug, _wants_github_repo_summary


def user_wants_docker_facts(question: str) -> bool:
    """Heuristic match for counts / lists against the host Docker daemon (sandbox)."""
    t = (question or "").lower().strip()
    if not t:
        return False
    if "docker-compose" in t or "compose file" in t or "dockerfile" in t:
        return False
    infra = ("docker" in t) or ("containers" in t) or (
        "container" in t and "image build" not in t and "from image" not in t
    )
    if not infra:
        return False
    return bool(
        "how many" in t
        or "how much" in t
        or "count" in t
        or "running" in t
        or "currently" in t
        or ("list" in t and ("container" in t or "docker" in t))
        or ("what " in t and ("container" in t or "docker" in t))
        or ("which " in t and ("container" in t or "docker" in t))
        or ("show" in t and ("container" in t or "docker" in t))
        or ("are there" in t and ("container" in t or "docker" in t))
        or t.strip() == "docker ps"
        or t.startswith("docker ps ")
    )


def user_wants_github_repo_facts(question: str) -> bool:
    """Heuristic: user is asking which GitHub repos the configured token can see."""
    t = (question or "").lower().strip()
    if not t:
        return False
    if "dockerfile" in t:
        return False
    repo_word = (
        "repo" in t
        or "repos" in t
        or "repository" in t
        or "repositories" in t
    )
    gh = "github" in t or "git hub" in t
    if gh and (
        "token" in t
        or "configured" in t
        or "connected" in t
        or "integration" in t
        or "pat" in t
        or "personal access" in t
    ):
        return True
    if gh and repo_word:
        return bool(
            "list" in t
            or "what " in t
            or "which " in t
            or "how many" in t
            or "show" in t
            or "see" in t
            or "visible" in t
            or "access" in t
            or "my " in t
            or "can i" in t
        )
    if repo_word and (
        "my repos" in t
        or "my repositories" in t
        or "repos can i" in t
        or "repos i can" in t
        or "repositories can i" in t
        or "repositories i can" in t
        or "repos do i have" in t
    ):
        return True
    return False


def user_wants_github_repo_architecture_summary(question: str) -> bool:
    """Heuristic: summarize / architect a specific GitHub repo (Chat can inject a live scan)."""
    q = (question or "").strip()
    if not q:
        return False
    if not _wants_github_repo_summary(q):
        return False
    slug = _extract_github_repo_slug(q)
    return bool(slug and "/" in slug)


def user_wants_desktop_bridge_facts(question: str) -> bool:
    """Heuristic: user is asking whether the desktop bridge / plugin is reachable."""
    t = (question or "").lower().strip()
    if not t:
        return False
    if "desktop bridge" in t or "bridge status" in t or "desktop plugin" in t:
        return True
    if "host.docker.internal" in t.replace(" ", ""):
        return True
    if "desktop_bridge" in t or "desktop bridge url" in t:
        return True
    if "bridge" in t and ("desktop" in t or "humyn" in t or "hap " in t or t.startswith("hap ")):
        return True
    if "bridge" in t and (
        "running" in t
        or "reachable" in t
        or " up" in t
        or "up?" in t
        or "health" in t
        or "healthz" in t
    ):
        return True
    return False


def _fmt_count(n: Any) -> str:
    if n is None:
        return "(unknown)"
    try:
        return str(int(n))
    except (TypeError, ValueError):
        return str(n)


def _docker_payload_to_prompt(payload: dict[str, Any]) -> str:
    n = payload.get("running_container_count")
    tbl = (payload.get("ps_stdout") or payload.get("stdout") or "").strip()
    err = (payload.get("stderr") or "").strip()
    lines = [
        "### Live Docker snapshot (from `execution:docker.read` / HAP sandbox)",
        "",
        f"- Containers running (**docker ps**, non-truncated list below): **{_fmt_count(n)}**",
    ]
    if tbl:
        lines.extend(["", "```text"] + tbl.splitlines()[:55] + ["```"])
    if err:
        lines.extend(["", "(docker/ps stderr)", "", "```text"] + err.splitlines()[:20] + ["```"])
    lines.extend([
        "",
        "Answer using this snapshot when reporting counts or container names.",
        "If stderr indicates Docker is unreachable, say so plainly.",
    ])
    return "\n".join(lines)


def _github_repos_payload_to_prompt(payload: dict[str, Any]) -> str:
    repos = payload.get("repos") if isinstance(payload.get("repos"), list) else []
    live = payload.get("live")
    mock = payload.get("mock")
    err = (payload.get("error") or "").strip()
    lines = [
        "### Live GitHub snapshot (`connector:github.read` / `list_my_repos`)",
        "",
        f"- **live** (token-backed API): **{live}**",
    ]
    if mock:
        lines.append("- **mock**: demo data or token unset — say so if the user expects real orgs.")
    if err:
        lines.extend(["", f"- **error**: `{err}`"])
    n = payload.get("count")
    if n is None and repos:
        n = len(repos)
    lines.extend(["", f"- Repos in this snapshot: **{_fmt_count(n)}** (capped server-side)", ""])
    for r in repos[:45]:
        if not isinstance(r, dict):
            continue
        fn = r.get("full_name") or r.get("name") or "?"
        priv = "private" if r.get("private") else "public"
        desc = (r.get("description") or "").strip()
        url = (r.get("html_url") or "").strip()
        branch = r.get("default_branch") or ""
        tail = f" — {desc}" if desc else ""
        b = f" [{branch}]" if branch else ""
        u = f" ({url})" if url else ""
        lines.append(f"- `{fn}` ({priv}){b}{tail}{u}")
    lines.extend([
        "",
        "Answer using this list when the user asks what repos they can see.",
        "If mock/offline, explain that `GITHUB_TOKEN` must be set for the connector.",
    ])
    return "\n".join(lines)


def _github_architecture_payload_to_prompt(payload: dict[str, Any], *, repo: str) -> str:
    """Turn ``repo_architecture_scan`` connector JSON into a system message for the LLM."""
    lines = [
        "### CRITICAL — GitHub repository scan (`connector:github.read` / `repo_architecture_scan`)",
        "",
        "Summarize **only** the repository named in this section. Do **not** substitute another project,",
        "framework, or well-known product (e.g. do not invent a different repo if the outline looks short).",
        "If the scan failed or is empty, say so and suggest the user pass `https://github.com/OWNER/REPO` or `OWNER/REPO`.",
        "",
        f"- **slug used in request**: `{repo}`",
        f"- **resolved repository** (if present): `{payload.get('repo') or '(none)'}`",
        f"- **live** (token-backed API): **{payload.get('live')}**",
    ]
    if payload.get("requested_repo") and str(payload.get("requested_repo")) != str(payload.get("repo") or ""):
        lines.append(f"- **requested_repo** (before resolution): `{payload.get('requested_repo')}`")
    tried = payload.get("candidates_tried")
    if isinstance(tried, list) and tried:
        lines.append(f"- **resolution attempts**: `{', '.join(str(x) for x in tried[:12])}`")
    if payload.get("mock"):
        lines.append("- **mock**: token missing or scan failed — treat outline as demo only if present.")
    err = (payload.get("error") or "").strip()
    if err:
        lines.extend(["", f"- **error**: `{err}`", "", str(payload.get("hint") or "").strip()])
    outline = (payload.get("outline") or "").strip()
    if outline:
        lines.extend(["", "Use the outline below as primary evidence for architecture / layout questions.", "", "```text", outline[:14_000]])
        if len(outline) > 14_000:
            lines.append("\n… (outline truncated for chat context)")
        lines.append("```")
    elif not err:
        lines.extend(["", "(No outline returned — say the scan returned empty.)"])
    lines.extend([
        "",
        "If the slug was guessed (e.g. `Name/Name` from “the Name repo”), the backend may have resolved it to your "
        "user account — trust **resolved repository** above. If it is still wrong, ask for `owner/name` or a full GitHub URL.",
    ])
    return "\n".join(lines)


def _desktop_bridge_payload_to_prompt(payload: dict[str, Any]) -> str:
    pretty = json.dumps(payload, indent=2, sort_keys=True)
    lines = [
        "### Live desktop bridge snapshot (`connector:desktop.read` / `bridge_status`)",
        "",
        "Use this JSON as the source of truth for reachability and configuration hints:",
        "",
        "```json",
        pretty[:4000],
        "```",
        "",
        "If `reachable` is false or `ok` is false, say the bridge is not healthy and point to "
        "`DESKTOP_BRIDGE_URL` / optional `DESKTOP_BRIDGE_TOKEN` (see contrib/desktop-bridge) and restart services.",
    ]
    return "\n".join(lines)


def _insert_system_messages_after_first(
    messages: list[LLMMessage], injections: list[LLMMessage],
) -> list[LLMMessage]:
    if not injections:
        return messages
    out = list(messages)
    start = 1 if out and out[0].role == "system" else 0
    for i, inj in enumerate(injections):
        out.insert(start + i, inj)
    return out


async def augment_chat_messages_with_live_hints(
    *,
    orch: Orchestrator,
    principal: Principal,
    messages: list[LLMMessage],
    hints_enabled: bool,
) -> list[LLMMessage]:
    """Inject factual read-only connector / execution snapshots when Chat asks for them."""
    if not hints_enabled:
        return messages
    last_user = next((m.content for m in reversed(messages) if m.role == "user"), "").strip()

    injections: list[LLMMessage] = []

    if user_wants_docker_facts(last_user) and principal.has_permission("execution:docker.read"):
        step = {
            "action": "execution:docker.read",
            "args": {"action": "summary", "session_id": "hap-live-chat"},
        }
        try:
            payload = await orch.invoke_readonly_execution(principal, step)
        except Exception as exc:
            injections.append(LLMMessage(
                role="system",
                content=(
                    "### Live Docker snapshot unavailable\n\n"
                    f"`execution:docker.read` failed (`{exc!s}`).\n\n"
                    "Answer using general Docker knowledge and note that HumynX could not query the sandbox engine."
                ),
            ))
        else:
            if isinstance(payload, dict):
                injections.append(LLMMessage(role="system", content=_docker_payload_to_prompt(payload)))

    if user_wants_github_repo_facts(last_user) and principal.has_permission("connector:github.read"):
        try:
            payload = await orch.invoke_readonly_connector(
                principal,
                capability="connector:github.read",
                connector_action="list_my_repos",
                args={"limit": 35},
            )
        except Exception as exc:
            injections.append(LLMMessage(
                role="system",
                content=(
                    "### Live GitHub snapshot unavailable\n\n"
                    f"`connector:github.read` / `list_my_repos` failed (`{exc!s}`).\n\n"
                    "Do not invent repo names; explain that the GitHub connector could not be reached."
                ),
            ))
        else:
            if isinstance(payload, dict):
                injections.append(LLMMessage(role="system", content=_github_repos_payload_to_prompt(payload)))

    if user_wants_github_repo_architecture_summary(last_user) and principal.has_permission("connector:github.read"):
        slug = _extract_github_repo_slug(last_user)
        if slug:
            try:
                payload = await orch.invoke_readonly_connector(
                    principal,
                    capability="connector:github.read",
                    connector_action="repo_architecture_scan",
                    args={
                        "repo": slug,
                        "max_tree_entries": 140,
                        "max_depth": 3,
                        "max_readme_chars": 12_000,
                    },
                )
            except Exception as exc:
                injections.append(
                    LLMMessage(
                        role="system",
                        content=(
                            "### Live GitHub repository scan unavailable\n\n"
                            f"`connector:github.read` / `repo_architecture_scan` failed (`{exc!s}`).\n\n"
                            "Do not invent repository layout; explain that HumynX could not fetch the repo. "
                            "Suggest confirming `GITHUB_TOKEN` and `owner/repo`, or using **Agent task** for a full run."
                        ),
                    )
                )
            else:
                if isinstance(payload, dict):
                    injections.append(
                        LLMMessage(
                            role="system",
                            content=_github_architecture_payload_to_prompt(payload, repo=slug),
                        )
                    )

    if user_wants_desktop_bridge_facts(last_user) and principal.has_permission("connector:desktop.read"):
        try:
            payload = await orch.invoke_readonly_connector(
                principal,
                capability="connector:desktop.read",
                connector_action="bridge_status",
                args={},
            )
        except Exception as exc:
            injections.append(LLMMessage(
                role="system",
                content=(
                    "### Live desktop bridge snapshot unavailable\n\n"
                    f"`connector:desktop.read` / `bridge_status` failed (`{exc!s}`).\n\n"
                    "Answer from general knowledge and note that HumynX could not query the bridge."
                ),
            ))
        else:
            if isinstance(payload, dict):
                injections.append(LLMMessage(role="system", content=_desktop_bridge_payload_to_prompt(payload)))

    if not injections:
        return messages
    return _insert_system_messages_after_first(messages, injections)
