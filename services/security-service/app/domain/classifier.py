"""Risk classification for proposed agent actions.

Inputs:  capability + args (typed) + target attributes.
Outputs: RiskAssessment (level, score, reasons, reversibility, blast_radius).

This implementation uses deterministic rules. A learned scorer can be plugged
in later behind the same interface.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

RiskLevel = Literal["safe", "caution", "destructive", "irreversible"]
Reversibility = Literal["reversible", "partial", "irreversible"]


@dataclass(slots=True)
class RiskAssessment:
    level: RiskLevel
    score: int
    reasons: list[str] = field(default_factory=list)
    reversibility: Reversibility = "reversible"
    blast_radius: int = 1
    target_env: str = "dev"
    dry_run_supported: bool = False
    requires_two_person: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "score": self.score,
            "reasons": self.reasons,
            "reversibility": self.reversibility,
            "blast_radius": self.blast_radius,
            "target_env": self.target_env,
            "dry_run_supported": self.dry_run_supported,
            "requires_two_person": self.requires_two_person,
        }


# Regex bank — treat as untrusted text and never execute these strings; they are
# only used for classification of an already-typed-and-validated command.
_DESTRUCTIVE_VERBS = re.compile(
    r"\b("
    r"rm\s+-rf|"
    r"shutdown|"
    r"reboot|"
    r"mkfs|"
    r"dd\s+if=|"
    r"chmod\s+-R\s+777|"
    r"chown\s+-R|"
    r":>\s*/dev/sda|"
    r"force[- ]?push|"
    r"reset\s+--hard|"
    r"branch\s+-D|"
    r"kubectl\s+delete|"
    r"helm\s+uninstall|"
    r"helm\s+delete|"
    r"terraform\s+destroy|"
    r"docker\s+rm\s+-f|"
    r"docker\s+system\s+prune|"
    r"aws\s+s3\s+rb|"
    r"aws\s+ec2\s+terminate|"
    r"DROP\s+(TABLE|DATABASE|SCHEMA)|"
    r"TRUNCATE\b|"
    r"DELETE\s+FROM"
    r")\b",
    re.IGNORECASE,
)
_SECRET_LEAK = re.compile(
    r"(AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})"
)
_PROD_HINTS = re.compile(r"\b(prod|production|prd)\b", re.IGNORECASE)
_FORCE_FLAGS = re.compile(r"(\s|^)(--force|-f|--no-preserve-root)\b")

# Capabilities the agent itself may auto-run when classified safe.
_READ_ONLY_CAPS = frozenset(
    {
        "execution:git.read",
        "execution:k8s.read",
        "execution:docker.read",
        "memory:read",
        "connector:jira.read",
        "connector:hr.read",
        "connector:slack.read",
        "connector:github.read",
        "connector:desktop.read",
        "connector:jenkins.read",
        "connector:gitlab.read",
        "connector:sonar.read",
        "connector:confluence.read",
        "connector:notion.read",
        "connector:gdrive.read",
        "agent:plan",
    }
)

# Connector-mediated write capabilities — caution by default, but never silent.
# (The full classifier below still factors in env/blast-radius/secret-leak.)
_CONNECTOR_WRITE_CAPS = frozenset(
    {
        "execution:k8s.write",
        "execution:docker.write",
        "connector:github.write",
        "connector:jira.write",
        "connector:jenkins.write",
        "connector:gitlab.write",
        "connector:slack.send",
        "connector:teams.send",
        "connector:confluence.write",
        "connector:notion.write",
        "connector:desktop.write",
    }
)


def classify_action(
    *,
    capability: str,
    args: dict[str, Any],
    target_env: str = "dev",
    blast_radius: int = 1,
    raw_command: str | None = None,
) -> RiskAssessment:
    """Score (capability, args) into a RiskAssessment."""
    score = 0
    reasons: list[str] = []
    level: RiskLevel = "safe"
    reversibility: Reversibility = "reversible"

    # 1. Capability baseline.
    if capability in _READ_ONLY_CAPS:
        score += 0
        reasons.append(f"capability {capability} is read-only")
    elif capability in _CONNECTOR_WRITE_CAPS:
        # Connector-mediated writes (Jenkins build trigger, GitHub PR merge,
        # k8s rollout restart, etc). They are caution-level by default and
        # escalate via the env/blast-radius rules below.
        score += 20
        reasons.append(f"capability {capability} writes via connector")
    elif capability.startswith("execution:"):
        score += 25
        reasons.append(f"capability {capability} mutates state")
    elif capability.startswith("connector:") and ".write" in capability:
        score += 15
        reasons.append(f"capability {capability} writes to external system")
    else:
        score += 5

    # 2. Command-text inspection (for shell-like capabilities).
    cmd = raw_command or str(args.get("command") or args.get("query") or "")
    if (
        not cmd
        and capability == "connector:desktop.write"
        and args.get("action") == "run_allowed_command"
        and isinstance(args.get("argv"), list)
    ):
        cmd = " ".join(str(x) for x in args["argv"])
    if not cmd and capability == "connector:desktop.write" and args.get("action") == "write_text_under_profile":
        cmd = str(args.get("content") or "")
    if cmd:
        if _DESTRUCTIVE_VERBS.search(cmd):
            score += 50
            reasons.append("command contains destructive verb")
            reversibility = "irreversible"
        if _FORCE_FLAGS.search(cmd):
            score += 15
            reasons.append("force flag detected")
            if reversibility == "reversible":
                reversibility = "partial"
        if _SECRET_LEAK.search(cmd):
            score += 30
            reasons.append("possible secret leak in arguments")

    # 3. Environment.
    env = (target_env or "dev").lower()
    if env == "prod" or _PROD_HINTS.search(cmd):
        score += 25
        reasons.append("targets production environment")
    elif env in {"staging", "stage"}:
        score += 8
        reasons.append("targets staging environment")

    # 4. Blast radius.
    if blast_radius >= 100:
        score += 20
        reasons.append(f"large blast radius ({blast_radius})")
    elif blast_radius >= 10:
        score += 10
        reasons.append(f"medium blast radius ({blast_radius})")

    # 5. Specific qualifier capabilities.
    if capability.endswith(":prod"):
        score += 15
        reasons.append("capability is prod-qualified")
    if "irreversible" in capability:
        score += 25
        reversibility = "irreversible"
        reasons.append("capability declared irreversible")

    score = max(0, min(100, score))

    if score < 10:
        level = "safe"
    elif score < 40:
        level = "caution"
    elif score < 70:
        level = "destructive"
    else:
        level = "irreversible"
        if reversibility == "reversible":
            reversibility = "partial"

    requires_two_person = (level == "irreversible") and (env == "prod")

    return RiskAssessment(
        level=level,
        score=score,
        reasons=reasons,
        reversibility=reversibility,
        blast_radius=blast_radius,
        target_env=env,
        dry_run_supported=capability.startswith(
            ("execution:k8s.", "execution:terraform.", "execution:docker.")
        ),
        requires_two_person=requires_two_person,
    )
