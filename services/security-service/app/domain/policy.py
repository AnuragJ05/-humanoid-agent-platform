"""Pure-Python evaluator for the OPA Rego policy in `policies/hap_rbac.rego`.

This is a *faithful subset* — just enough to evaluate the rules in the bundle
without requiring a sidecar OPA process. The Rego file remains the source of
truth; in prod, swap `evaluate()` to call OPA over HTTP.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class PolicyDecision:
    allow: bool
    require_two_person: bool
    reasons: list[str]


def evaluate(*, user: dict[str, Any], action: str, resource: dict[str, Any]) -> PolicyDecision:
    roles = user.get("roles") or []
    perms = set(user.get("permissions") or [])

    allow = (
        "admin" in roles
        or action in perms
        or "*" in perms
    )

    rev = (resource.get("reversibility") or "").lower()
    env = (resource.get("env") or "").lower()
    require_two_person = (
        action == "execution:k8s.delete:prod"
        or action == "execution:terraform.apply:prod"
        or (action.endswith(":prod") and "delete" in action)
        or (env == "prod" and rev == "irreversible")
    )

    reasons: list[str] = []
    if not allow:
        reasons.append(f"missing permission: {action}")
    if require_two_person:
        reasons.append("policy requires two distinct approvers")

    return PolicyDecision(allow=allow, require_two_person=require_two_person, reasons=reasons)
