"""Jira connector — uses atlassian-python-api if creds set, else mock."""

from __future__ import annotations

import re
from typing import Any

from app.env_resolve import getenv_for_connector
from app.registry import ActionSpec, ExecCtx


def _looks_like_jira_project_key(key: str) -> bool:
    """Typical Jira project keys: uppercase letters/digits/underscore, 2–20 chars."""
    k = key.strip().upper()
    return bool(re.fullmatch(r"[A-Z][A-Z0-9_]{1,19}", k))


def _likely_jira_space_display_name(raw: str) -> bool:
    """Heuristic: 'HumynX' is a space title; 'SCRUM' / 'scrum' are keys."""
    t = raw.strip()
    if not t or not any(c.isalpha() for c in t):
        return False
    if t.isupper() and len(t) <= 16:
        return False
    if t.islower():
        return False
    return bool(re.search(r"[a-z]", t) and re.search(r"[A-Z]", t))


def _resolve_create_issue_project(args: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return ``(project_key, error)``. API requires **key** (SCRUM), not space name (HumynX)."""
    raw = str(args.get("project_key") or args.get("project") or "").strip()
    default = getenv_for_connector("jira", "JIRA_DEFAULT_PROJECT")
    default_s = str(default or "").strip().upper() if default else ""

    if not raw:
        if default_s and _looks_like_jira_project_key(default_s):
            return default_s, None
        return "PROJ", None

    if _likely_jira_space_display_name(raw):
        if default_s and _looks_like_jira_project_key(default_s):
            return default_s, None
        return None, (
            f"Project \"{raw}\" looks like a Jira Space **name**, not the project **key**. "
            "Use the key from the board URL (…/projects/SCRUM/… → SCRUM), pass projectKey in args, "
            "or set JIRA_DEFAULT_PROJECT in tool-connector env."
        )

    key = raw.upper()
    if not _looks_like_jira_project_key(key):
        return None, f"Invalid project key {raw!r} (expected something like SCRUM from the /projects/SCRUM/ URL)."
    return key, None


def _jira_cloud_flag(url: str | None) -> bool:
    """Jira Cloud vs Server/Data Center: ``cloud=True`` only for Cloud API shape."""
    raw = getenv_for_connector("jira", "JIRA_CLOUD")
    if raw is not None and str(raw).strip() != "":
        v = str(raw).strip().lower()
        if v in ("1", "true", "yes", "y", "cloud"):
            return True
        if v in ("0", "false", "no", "n", "server", "datacenter", "dc", "onprem", "on-prem"):
            return False
    if not url:
        return True
    return ".atlassian.net" in url.lower()


class JiraConnector:
    name = "jira"
    capabilities = ("connector:jira.read", "connector:jira.write")

    def __init__(self) -> None:
        self._sig: tuple[str | None, str | None, str | None] | None = None
        self._cli = None

    def _jira(self):
        url = getenv_for_connector("jira", "JIRA_URL")
        user = getenv_for_connector("jira", "JIRA_USER")
        token = getenv_for_connector("jira", "JIRA_TOKEN")
        sig = (url, user, token)
        if sig != self._sig:
            self._sig = sig
            self._cli = None
            if url and user and token:
                try:
                    from atlassian import Jira  # type: ignore[import-not-found]

                    self._cli = Jira(
                        url=url,
                        username=user,
                        password=token,
                        cloud=_jira_cloud_flag(url),
                    )
                except Exception:
                    self._cli = None
        return self._cli

    @property
    def live(self) -> bool:
        return self._jira() is not None

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec(name="search",            description="JQL search",                  capability="connector:jira.read"),
            ActionSpec(name="get_issue",         description="Fetch an issue",              capability="connector:jira.read"),
            ActionSpec(name="list_transitions",  description="List transitions on issue",   capability="connector:jira.read"),
            ActionSpec(name="create_issue",      description="Create an issue",             capability="connector:jira.write"),
            ActionSpec(name="add_comment",       description="Comment on an issue",         capability="connector:jira.write"),
            ActionSpec(name="transition",        description="Transition an issue",         capability="connector:jira.write"),
        ]

    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict[str, Any]:
        if action == "search":
            jql = args.get("jql") or "assignee = currentUser() AND statusCategory != Done"
            if self.live:
                try:
                    issues = self._jira().jql(jql, limit=20)  # type: ignore[union-attr]
                    return {"live": True, "issues": issues.get("issues", [])}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_search(jql)}
            return {"live": False, "mock": True, **_mock_search(jql)}

        if action == "get_issue":
            key = args.get("key", "PROJ-123")
            if self.live:
                try:
                    return {"live": True, "issue": self._jira().issue(key)}  # type: ignore[union-attr]
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_issue(key)}
            return {"live": False, "mock": True, **_mock_issue(key)}

        if action == "create_issue":
            summary = args.get("summary", "(no summary)")
            proj_resolved, proj_err = _resolve_create_issue_project(args)
            if proj_err or not proj_resolved:
                return {
                    "live": False,
                    "mock": True,
                    "ok": False,
                    "error": proj_err or "missing project key",
                    "summary": summary,
                }
            project = proj_resolved
            _not_configured = (
                "Jira is not live: set JIRA_URL, JIRA_USER, and JIRA_TOKEN for tool-connector-service "
                "(see infrastructure/docker/.env) or save credentials in the Plugin Marketplace. "
                "GET /connectors/jira — live must be true."
            )
            if not self.live:
                return {
                    "live": False,
                    "mock": True,
                    "ok": False,
                    "error": _not_configured,
                    "project": project,
                    "summary": summary,
                }
            try:
                raw_type = args.get("issuetype", "Task")
                if isinstance(raw_type, dict):
                    issuetype: dict[str, str] = raw_type  # type: ignore[assignment]
                else:
                    issuetype = {"name": str(raw_type)}
                fields: dict[str, Any] = {
                    "project": {"key": str(project)},
                    "summary": str(summary),
                    "issuetype": issuetype,
                }
                desc = args.get("description", "")
                if desc not in (None, ""):
                    fields["description"] = desc
                res = self._jira().issue_create(fields=fields)  # type: ignore[union-attr]
                key: str | None = None
                if isinstance(res, dict):
                    key = res.get("key") if isinstance(res.get("key"), str) else None
                if not key:
                    return {
                        "live": True,
                        "ok": False,
                        "error": f"Jira create returned no issue key: {res!r}",
                        "project": project,
                        "summary": summary,
                    }
                return {"live": True, "key": key, "ok": True}
            except Exception as exc:
                msg = str(exc).strip() or type(exc).__name__
                resp = getattr(exc, "response", None)
                if resp is not None:
                    text = getattr(resp, "text", "") or ""
                    text = text.strip()[:1200]
                    if text:
                        msg = f"{msg} | {text}"
                return {
                    "live": False,
                    "mock": True,
                    "ok": False,
                    "error": msg,
                    "project": project,
                    "summary": summary,
                }

        if action == "add_comment":
            key = args.get("key", "PROJ-123")
            body = args.get("body", "Acknowledged by HAP.")
            if self.live:
                try:
                    self._jira().issue_add_comment(key, body)  # type: ignore[union-attr]
                    return {"live": True, "ok": True, "key": key}
                except Exception as exc:
                    return {"live": False, "mock": True, "ok": False, "error": str(exc), "key": key, "body": body}
            return {
                "live": False,
                "mock": True,
                "ok": False,
                "error": "Jira is not live (missing JIRA_URL / JIRA_USER / JIRA_TOKEN).",
                "key": key,
                "body": body,
            }

        if action == "list_transitions":
            key = args.get("key", "PROJ-123")
            if self.live:
                try:
                    res = self._jira().get_issue_transitions(key)  # type: ignore[union-attr]
                    return {"live": True, "key": key, "transitions": res}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_transitions(key)}
            return {"live": False, "mock": True, **_mock_transitions(key)}

        if action == "transition":
            key = args.get("key", "PROJ-123")
            to = args.get("to", "Done")
            if self.live:
                try:
                    self._jira().set_issue_status(key, to)  # type: ignore[union-attr]
                    return {"live": True, "ok": True, "key": key, "to": to}
                except Exception as exc:
                    return {"live": False, "mock": True, "ok": False, "error": str(exc), "key": key, "to": to}
            return {
                "live": False,
                "mock": True,
                "ok": False,
                "error": "Jira is not live (missing JIRA_URL / JIRA_USER / JIRA_TOKEN).",
                "key": key,
                "to": to,
            }

        return {"connector": "jira", "action": action, "args": args, "stub": True}


def _mock_search(jql: str) -> dict[str, Any]:
    return {
        "jql": jql,
        "issues": [
            {"key": "PROJ-1284", "summary": "Investigate payments retries",  "status": "In Progress", "assignee": "alice"},
            {"key": "PROJ-1283", "summary": "Add metrics for orders",         "status": "To Do",       "assignee": "bob"},
            {"key": "PROJ-1278", "summary": "Refactor session middleware",    "status": "In Review",   "assignee": "carol"},
        ],
    }


def _mock_issue(key: str) -> dict[str, Any]:
    return {
        "key": key,
        "summary": "Investigate payments retries",
        "status": "In Progress",
        "assignee": "alice",
        "description": "Customer reports 5xx spikes during peak. Investigate retry policy.",
    }


def _mock_transitions(key: str) -> dict[str, Any]:
    return {
        "key": key,
        "transitions": [
            {"id": "11", "name": "To Do"},
            {"id": "21", "name": "In Progress"},
            {"id": "31", "name": "In Review"},
            {"id": "41", "name": "Done"},
        ],
    }
