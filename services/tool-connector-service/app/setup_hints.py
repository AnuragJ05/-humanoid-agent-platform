"""Human-readable setup hints for marketplace UI.

Credentials can come from ``infrastructure/docker/.env`` (12-factor) or from
the marketplace **Save** action, which persists values server-side (see
``HAP_CONNECTOR_SECRETS_PATH``). Browser storage is not used for secrets.
"""

from __future__ import annotations

from typing import Any

_DEFAULT_STEPS = [
    "Optional: enter values below and click Save (stored in the connector secrets file on the server).",
    "Or open infrastructure/docker/.env (copy from .env.example if needed).",
    "After changing only .env: docker compose restart tool-connector-service (not needed for Save from UI).",
    "Return here and click Refresh.",
]


def _stub(title: str, summary: str) -> dict[str, Any]:
    return {
        "title": title,
        "summary": summary,
        "stub": True,
        "env_vars": [],
        "extra_notes": "These entries are roadmap stubs in the registry; live mode requires a future implementation.",
    }


_HINTS: dict[str, dict[str, Any]] = {
    "github": {
        "title": "GitHub",
        "summary": (
            "Fine-grained or classic PAT with repo scope. Repo architecture scans resolve "
            "`Name/Name` guesses to your user or org-affiliated repos when the token can see them."
        ),
        "env_vars": ["GITHUB_TOKEN"],
        "docs_url": "https://github.com/settings/tokens",
    },
    "jira": {
        "title": "Jira (Cloud or Server)",
        "summary": (
            "Cloud: API token + Atlassian account email; URL like https://your-site.atlassian.net. "
            "Server/Data Center: set JIRA_CLOUD=0 and use your Jira base URL + compatible auth. "
            "create_issue needs the project **key** (SCRUM in …/projects/SCRUM/…); set JIRA_DEFAULT_PROJECT if planners pass the Space name."
        ),
        "env_vars": ["JIRA_URL", "JIRA_USER", "JIRA_TOKEN", "JIRA_CLOUD", "JIRA_DEFAULT_PROJECT"],
        "docs_url": "https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/",
    },
    "slack": {
        "title": "Slack",
        "summary": "Bot token with chat:write and channels:read (adjust to your needs).",
        "env_vars": ["SLACK_BOT_TOKEN"],
        "docs_url": "https://api.slack.com/apps",
    },
    "kubectl": {
        "title": "Kubernetes",
        "summary": "Mount a kubeconfig into the container and point KUBECONFIG at that path.",
        "env_vars": ["KUBECONFIG"],
        "extra_notes": (
            "Example mount in docker-compose: ~/.kube/config:/root/.kube/config:ro "
            "with KUBECONFIG=/root/.kube/config"
        ),
    },
    "jenkins": {
        "title": "Jenkins",
        "summary": "Use an API token (not your login password).",
        "env_vars": ["JENKINS_URL", "JENKINS_USER", "JENKINS_TOKEN"],
    },
    "docker": {
        "title": "Docker",
        "summary": "Mount the host Docker socket and set DOCKER_HOST for docker-py.",
        "env_vars": ["DOCKER_HOST"],
        "extra_notes": (
            "Compose should include /var/run/docker.sock → /var/run/docker.sock, "
            "DOCKER_HOST=unix:///var/run/docker.sock, and run this service as root (see "
            "docker-compose) so the process can open the socket."
        ),
    },
    "desktop": {
        "title": "Desktop bridge (host PC)",
        "summary": (
            "Run contrib/desktop-bridge on your machine (127.0.0.1:18795). "
            "Docker Compose sets DESKTOP_BRIDGE_URL for tool-connector-service when unset in .env. "
            "DESKTOP_BRIDGE_TOKEN is optional on loopback; set the same token in .env and on the bridge for stricter auth. "
            "There is nothing to paste here — use .env or deployment env if you need overrides."
        ),
        "env_vars": [],
        "steps": [
            "On the host: cd contrib/desktop-bridge && pip install -r requirements.txt && python main.py",
            "Optional overrides: set DESKTOP_BRIDGE_URL and/or DESKTOP_BRIDGE_TOKEN in infrastructure/docker/.env, then restart tool-connector-service.",
            "Click Refresh status in the Setup panel (or Refresh at the top of this page) after the bridge is running.",
        ],
        "extra_notes": (
            "Linux engine: add extra_hosts host.docker.internal:host-gateway to tool-connector-service. "
            "The bridge binds 127.0.0.1 only — HAP containers reach it via the host gateway. "
            "Optional Open Interpreter–style host commands: on the machine running the bridge, set "
            "DESKTOP_BRIDGE_CMD_ALLOWLIST (comma-separated names, e.g. echo,where) to enable "
            "action run_allowed_command with argv (no shell). read_text_under_profile / write_text_under_profile "
            "are enforced on the bridge (DESKTOP_BRIDGE_MAX_READ_BYTES / DESKTOP_BRIDGE_MAX_WRITE_BYTES)."
        ),
    },
    "gitlab": _stub("GitLab", "connector not implemented yet — shows ping only."),
    "sonarqube": _stub("SonarQube", "connector not implemented yet — shows ping only."),
    "teams": _stub("Microsoft Teams", "connector not implemented yet — shows ping only."),
    "aws": _stub("AWS", "connector not implemented yet — shows ping only."),
    "terraform": _stub("Terraform", "connector not implemented yet — shows ping only."),
    "confluence": _stub("Confluence", "connector not implemented yet — shows ping only."),
    "notion": _stub("Notion", "connector not implemented yet — shows ping only."),
    "gdrive": _stub("Google Drive", "connector not implemented yet — shows ping only."),
    "hr": _stub("HR / directory", "connector not implemented yet — shows ping only."),
}


def env_vars_for_connector(name: str) -> list[str]:
    """Environment variable names this connector accepts (non-stub only)."""
    base = _HINTS.get(name)
    if not base or base.get("stub"):
        return []
    return list(base.get("env_vars") or [])


def setup_hint_for_connector(name: str, *, live: bool) -> dict[str, Any]:
    """Return JSON-serializable guidance shown when `live` is false."""
    if live:
        return {"configured": True}

    base = _HINTS.get(name)
    if base is None:
        return {
            "configured": False,
            "stub": False,
            "title": "Connector",
            "summary": (
                "Set the environment variables listed for this integration, "
                "then restart tool-connector-service."
            ),
            "env_vars": [],
            "steps": _DEFAULT_STEPS,
        }

    out = dict(base)
    out["configured"] = False
    out.setdefault("steps", _DEFAULT_STEPS)
    return out
