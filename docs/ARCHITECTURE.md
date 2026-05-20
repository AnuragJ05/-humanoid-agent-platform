# Architecture Overview

## 1. Architectural style

- **Microservices** with a single API Gateway as ingress.
- **Event-driven** internal bus (Redis Streams in dev, Kafka in prod) for async agent steps and audit fan-out.
- **Domain-driven** boundaries: `auth`, `agent`, `execution`, `memory`, `voice`, `security`, `audit`, `connector`.
- **Hexagonal / clean** inside each service: `domain → application → adapters`. No framework leaking into the domain layer.
- **Zero-trust networking**: every service-to-service call is mTLS-authenticated and short-lived-JWT-authorized.

## 2. Service catalog

Default **`docker-compose.yml`** runs a **subset** of these (no Vault, MinIO, observability stack, voice-service, or notification-service in that file). The table below is the **logical** platform layout.

| Service              | Port | Responsibility                                                                 | Key tech                       |
|----------------------|------|--------------------------------------------------------------------------------|--------------------------------|
| api-gateway          | 8000 | Ingress, AuthN propagation, rate limiting, request tracing                     | FastAPI, slowapi, opentelemetry|
| auth-service         | 8001 | OIDC integration with Keycloak, RBAC role resolution, token issuance           | FastAPI, Authlib               |
| agent-service        | 8002 | Multi-agent graph (LangGraph), planner, dispatcher, role agents                | FastAPI, LangGraph, LangChain  |
| execution-service    | 8003 | Sandboxed tool execution: shell, git, kubectl, docker, browser                 | FastAPI, Celery, Firejail/gVisor|
| security-service     | 8004 | Command classification, risk scoring, approval queue, OPA policies             | FastAPI, OPA (rego)            |
| memory-service       | 8005 | RAG + episodic/semantic/task/conversation memory                               | FastAPI, pgvector, sentence-transformers|
| voice-service        | 8006 | STT (Whisper), TTS, wake-word, barge-in                                        | FastAPI, faster-whisper, WebSocket|
| audit-service        | 8007 | Append-only audit log, tamper-evident hash-chained                             | FastAPI, Postgres              |
| notification-service | 8008 | Email / Slack / Teams / WebSocket push                                         | FastAPI                        |
| tool-connector-svc   | 8009 | Pluggable adapters: GitHub, Jira, Jenkins, Sonar, Slack, K8s, AWS, Vault       | FastAPI, plugin loader         |

Datastores: **Postgres 16 + pgvector**, **Redis 7**, **Vault**, **Keycloak**, **MinIO** (artifacts), **Loki + Tempo + Prometheus + Grafana**.

## 3. Cross-cutting concerns

- **Logging**: structlog → JSON → Loki. Every log line carries `request_id`, `user_id`, `agent_id`, `task_id`, `trace_id`.
- **Tracing**: OpenTelemetry SDK in every service; spans propagate over HTTP and Redis Streams.
- **Metrics**: Prometheus client; per-service RED metrics + agent-specific (steps/sec, tokens/sec, approval-wait-ms).
- **Config**: pydantic-settings, 12-factor, `.env` for dev, Vault for prod secrets.
- **Errors**: a single `HAPError` hierarchy in `hap_shared.errors`; FastAPI exception handlers turn them into RFC 7807 responses.

## 4. Sequence — voice command to safe execution

```mermaid
sequenceDiagram
    participant U as User
    participant FE as Frontend (Avatar)
    participant GW as API Gateway
    participant V as Voice Svc
    participant AG as Agent Orch.
    participant SEC as Security Svc
    participant EX as Execution Svc
    participant TC as Tool Connector
    participant AUD as Audit Svc

    U->>FE: "Delete the failed pod in prod"
    FE->>GW: WSS audio stream
    GW->>V: stream
    V-->>AG: transcript + intent
    AG->>AG: plan(role=DevOpsAgent)
    AG->>SEC: classify("kubectl delete pod -n prod ...")
    SEC-->>AG: risk=92 (irreversible, prod)
    AG->>FE: APPROVAL_REQUIRED + diff/preview
    U->>FE: approves
    FE->>GW: approval token
    GW->>SEC: validate approval
    SEC-->>EX: signed execution ticket
    EX->>TC: kubectl delete pod ... (sandboxed)
    TC-->>EX: result
    EX-->>AG: result
    AG-->>V: speak summary
    V-->>FE: TTS stream + lip-sync visemes
    EX-->>AUD: append audit record (hash-chained)
```

## 5. Data flow — RAG over a repo

```mermaid
sequenceDiagram
    participant AG as Agent
    participant MEM as Memory Svc
    participant EX as Execution Svc
    participant LLM as LLM Provider

    AG->>EX: clone repo (read-only sandbox)
    EX-->>AG: workspace path
    AG->>MEM: index(workspace)
    MEM->>MEM: chunk + embed (sentence-transformers)
    MEM->>MEM: upsert pgvector
    AG->>MEM: search("payment retry logic")
    MEM-->>AG: top-k chunks
    AG->>LLM: prompt(plan + retrieved context)
    LLM-->>AG: response
```

## 6. Failure & resilience

- **Timeouts** everywhere (httpx default 30s, agent step 5min hard cap).
- **Retries**: tenacity with jittered exponential backoff. Idempotency keys on every write to Tool Connector.
- **Circuit breakers** around every external SaaS connector.
- **Saga** pattern for multi-step destructive flows: every step has a documented compensating action; if any step fails after approval, the orchestrator runs compensations and writes a `partial_failure` audit row.
- **Dead-letter** queue in Redis for poisoned agent messages.

## 7. Scale assumptions

- 500 concurrent users, 50 concurrent voice sessions, 200 active agent tasks.
- Stateless services scale horizontally; agent-service uses sticky sessions per task.
- Postgres primary + read replica; pgvector partitioned by `tenant_id`.

See [`HLD.md`](./HLD.md) for component-level diagrams and [`LLD.md`](./LLD.md) for class/module designs.
