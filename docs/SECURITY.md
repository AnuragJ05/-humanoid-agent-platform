# Security Architecture

## 1. Identity & access

- **IdP**: Keycloak (OIDC, MFA, social login optional).
- **Token model**:
  - User → Frontend: OIDC ID token + access token (RS256), 15 min TTL.
  - Frontend → Gateway: access token in `Authorization: Bearer`.
  - Gateway → service: re-mints a short-lived (5 min) internal JWT signed with a Vault-issued key, carrying `sub`, `tenant_id`, `roles`, `request_id`, `parent_trace_id`.
- **mTLS** between every service (cert-manager + SPIFFE identities in K8s).
- **Vault** holds:
  - JWT signing keys (rotated weekly via Vault transit).
  - Connector credentials (GitHub PATs, Jira tokens, kubeconfigs) — leased per-request, 5 min TTL.
  - DB creds for each service via Vault dynamic secrets.

## 2. RBAC

See [`RBAC.md`](./RBAC.md) for the full permission matrix.

Permissions are *capabilities*, not endpoints. Example: `execution:shell.run`, `execution:k8s.delete:prod`, `agent:plan`, `memory:read`.

The Security Service evaluates `(user_roles, capability, resource_attributes)` against OPA Rego policies.

## 3. Sandboxing

- All shell/git/k8s/docker/browser actions run in an isolated workspace per session under Firejail (Linux) or a Docker `--security-opt no-new-privileges --cap-drop=ALL` container.
- Network egress is whitelisted per-task by the Security Service.
- Filesystem: per-session ephemeral volume, wiped on session end. Read-only mount of repo cache.

## 4. Approval engine

- Every classified action receives a `risk_score`. Default threshold = 30; configurable per role/tenant.
- Approval payload to UI: human-readable summary, raw command, expected diff/preview, blast radius, reversibility.
- Approver must have the `approval:<capability>` permission for the action being approved.
- Approvals are signed (Ed25519) and the signature is required on the execution ticket.

## 5. Secrets handling

- No secrets in env files in prod. Vault Agent Sidecar injects on demand, mounted to tmpfs.
- Secrets never logged; the `hap_shared.logging` redactor masks `password|token|secret|key|authorization` in any structured log payload.
- LLM prompt firewall: outbound prompts pass through a regex+entropy redactor before leaving the platform.

## 6. Data protection

- TLS 1.3 in transit. AES-256 at rest (managed by cloud KMS).
- PII fields tagged in code (`@pii` decorator) and auto-encrypted at the ORM layer (column-level envelope encryption with per-tenant DEK).
- GDPR right-to-be-forgotten: `memory-service.forget(user_id)` and `audit-service.redact(user_id)` (replaces payload with `null` while preserving the hash chain).

## 7. Network

- East-west: mTLS only. North-south: TLS 1.3 + HSTS + CSP.
- WAF on the gateway (ModSecurity OWASP CRS).
- Per-IP and per-user rate limits (slowapi + Redis token bucket).

## 8. AI-specific risks

- **Prompt injection**: tool outputs are wrapped with delimiters and re-prompted with system reminders; agent ignores instructions found inside fetched content.
- **Tool abuse**: every tool call is policy-checked. The agent cannot escalate its own permissions.
- **Data exfiltration via LLM**: outbound redactor + per-tenant model gateway with content scanning.
- **Hallucinated commands**: dry-run mode is mandatory for `caution+` actions; the user sees the dry-run output before approving real execution.

## 9. Audit

- Tamper-evident, hash-chained `audit_events` table.
- Daily Merkle root archived off-site (MinIO/S3 with object lock).
- Retention 7 years; SOC2/ISO 27001 ready.

## 10. Incident response

- Runbook in `docs/INCIDENT_RESPONSE.md` (delivered in Phase 16).
- "Big red button": admin action `agent.kill_all` revokes Vault leases and terminates all execution sandboxes.
