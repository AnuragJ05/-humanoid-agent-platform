# Threat Model — STRIDE

Scope: Humanoid AI Operating Agent, all services and data flows.

| #  | Threat                                                                 | STRIDE | Asset / Surface              | Likelihood | Impact | Mitigation                                                                                          |
|----|------------------------------------------------------------------------|--------|------------------------------|-----------:|-------:|-----------------------------------------------------------------------------------------------------|
| 1  | Stolen user JWT replayed                                               | S      | API Gateway                  | Med        | High   | Short TTL (15m), mTLS east-west, IP+UA binding optional, refresh-token rotation                     |
| 2  | Internal service spoofing another                                      | S      | Service mesh                 | Low        | High   | mTLS + SPIFFE identities; gateway re-mints internal JWT per call                                    |
| 3  | Audit log tampering                                                    | T      | audit-service                | Low        | High   | Hash-chained rows, daily Merkle root to immutable storage                                           |
| 4  | Approval bypass via race                                               | T,E    | security-service             | Med        | Crit   | Execution ticket signed Ed25519; nonce + 60s TTL; replay store in Redis                             |
| 5  | Prompt injection from fetched web/Jira content                         | T,I    | agent-service                | High       | High   | Delimit + re-prompt, system reminders, refuse to execute commands sourced from tool output         |
| 6  | LLM exfiltrates PII via outbound prompt                                | I      | agent-service                | Med        | High   | Outbound redactor (regex + entropy + PII NER); per-tenant gateway with content scan                |
| 7  | Tool connector creds leaked in logs                                    | I      | tool-connector-service       | Med        | High   | Vault dynamic creds, per-request 5-min lease; log redactor; secret-detection in CI                 |
| 8  | DoS via voice WS flood                                                 | D      | voice-service                | Med        | Med    | Per-user concurrency caps, rate limit at gateway, audio frame size limits                          |
| 9  | DoS via LLM cost amplification                                         | D      | agent-service                | High       | Med    | Per-user token quotas, per-task max steps, circuit breaker on provider errors                      |
| 10 | Privilege escalation via crafted tool args                             | E      | execution-service            | Med        | Crit   | Args validated via pydantic schema per tool; OPA policy on resolved command; sandbox `--cap-drop=ALL`|
| 11 | Container escape from sandbox                                          | E      | execution-service            | Low        | Crit   | gVisor / Firejail; seccomp; non-root; read-only rootfs; no host paths mounted                       |
| 12 | Malicious connector plugin                                             | E,T    | tool-connector-service       | Low        | Crit   | Signed plugin manifests; allow-list in config; capability-based registration                       |
| 13 | SSRF from tool that fetches URLs                                       | I,E    | execution-service            | Med        | High   | Egress allow-list per task; block link-local/metadata IPs; DNS pinning                              |
| 14 | Memory poisoning (attacker plants malicious "facts")                   | T,I    | memory-service               | Med        | High   | Source-tagged memory items; trust score per source; agent re-validates retrieved facts             |
| 15 | Voice replay attack                                                    | S      | voice-service                | Low        | Med    | Liveness detection optional; voice channel is *one* signal — never the sole authorizer for risky ops|
| 16 | Approval phishing (fake approval prompt)                               | S      | frontend                     | Med        | High   | Approval prompts include CSP-locked component, signed by gateway, displayed only inside main app   |
| 17 | Supply-chain compromise of LLM provider                                | T,I    | agent-service                | Low        | High   | Pluggable providers, prompt-level data minimization, optional local LLM mode                       |
| 18 | Insider abuse (admin runs destructive ops)                             | E,R    | all                          | Low        | Crit   | Two-person approval for `irreversible` + `prod`; audit alerts to SecOps; Vault break-glass workflow|
| 19 | Repudiation of action by user                                          | R      | audit-service                | Low        | Med    | Signed approval payloads bound to user identity + WebAuthn step-up for high-risk                   |
| 20 | Cross-tenant data leak via vector search                               | I      | memory-service               | Med        | High   | `tenant_id` enforced in every query; row-level security in Postgres; per-tenant index partitions    |

## Trust boundaries

1. **Internet ↔ Gateway**: untrusted → trusted-edge.
2. **Gateway ↔ Services**: trusted-edge → trusted (mTLS).
3. **Services ↔ LLM provider**: trusted → semi-trusted (outbound redaction, cost caps).
4. **Services ↔ Tool connectors → SaaS**: trusted → external (per-request creds, allow-listed egress).
5. **Execution sandbox**: lowest privilege, no inbound trust.

## Required reviews

- Quarterly threat-model refresh.
- Pre-release pen-test for any change touching the approval engine or sandbox.
