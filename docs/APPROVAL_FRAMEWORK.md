# Human Approval Framework

## 1. Modes

| Mode               | Behavior                                                                 |
|--------------------|--------------------------------------------------------------------------|
| **auto**           | Only `safe` (read-only) actions execute. Anything `caution+` is blocked. |
| **assisted**       | Agent proposes a plan; user accepts/rejects each step.                   |
| **manual**         | Every classified-as-risky action pauses until the user approves.         |

The active mode is on the `agent_session` row and is editable mid-session by the user.

## 2. Risk classification

The Security Service computes:

```
RiskAssessment {
  level: safe | caution | destructive | irreversible
  score: 0..100
  reasons: [string]
  reversibility: reversible | partial | irreversible
  blast_radius: 1..N (resources affected)
  target_env: dev | staging | prod
  dry_run_supported: bool
}
```

Default thresholds:

| Mode      | Auto-execute up to | Approval required at |
|-----------|--------------------|----------------------|
| auto      | safe (≤9)          | caution+ (blocked)   |
| assisted  | safe (≤9)          | caution (10–39)      |
| manual    | nothing            | every step           |

`destructive (40–69)` and `irreversible (70–100)` always require explicit approval, regardless of mode.

## 3. Approval payload (UI)

The approval modal must show:

1. **Plain English summary** of what will happen.
2. **The exact command/API call** (verbatim).
3. **Dry-run output** if the tool supports it.
4. **Diff preview** for git/k8s/terraform actions.
5. **Blast radius** ("affects 12 pods in `prod/payments`").
6. **Reversibility** ("⚠ irreversible — no undo").
7. **Suggested rollback** when applicable.
8. Required: type the resource name or click hold-to-confirm for `irreversible`.

## 4. Two-person rule

For `irreversible` + `target_env=prod`, two distinct approvers with `approval:execute:irreversible` must approve within a 15-minute window. The execution ticket is signed by both.

## 5. Execution ticket

```
ExecutionTicket {
  ticket_id: uuid
  task_step_id: uuid
  capability: string
  args_hash: sha256
  approvers: [user_id]
  signatures: [Ed25519]
  issued_at: ts
  expires_at: ts (issued_at + 60s)
  nonce: uuid
}
```

The Execution Service refuses any invocation without a valid ticket; replays are rejected via Redis nonce store.

## 6. Audit

Every approval/denial writes an `audit_event` linked to the `task_step` with the full payload, IP, UA, and signature.
