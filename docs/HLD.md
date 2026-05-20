# High-Level Design (HLD)

## 1. Component diagram

```mermaid
flowchart LR
    subgraph Client
      FE[React Frontend<br/>Humanoid Avatar + Dashboard]
    end

    subgraph Edge
      GW[API Gateway<br/>FastAPI]
    end

    subgraph Identity
      KC[Keycloak<br/>OIDC + IdP]
      AUTH[Auth Service]
      VAULT[Hashicorp Vault]
    end

    subgraph Agent
      AGENT[Agent Orchestrator<br/>LangGraph]
      MEM[Memory Service<br/>pgvector RAG]
      VOICE[Voice Service<br/>STT/TTS]
    end

    subgraph SafeExec
      SEC[Security Service<br/>Policy + Approval]
      EX[Execution Service<br/>Sandbox Runner]
      TOOLS[Tool Connector Service]
    end

    subgraph Data
      PG[(Postgres 16<br/>+ pgvector)]
      REDIS[(Redis 7)]
      MINIO[(MinIO Artifacts)]
    end

    subgraph Observe
      OTEL[OpenTelemetry Collector]
      PROM[Prometheus]
      GRAF[Grafana]
      LOKI[Loki]
      TEMPO[Tempo]
    end

    subgraph Audit
      AUD[Audit Service<br/>hash-chained log]
      NOTIF[Notification Service]
    end

    FE -->|HTTPS/WSS| GW
    GW --> AUTH
    GW --> AGENT
    GW --> VOICE
    GW --> SEC
    GW --> AUD
    AUTH --> KC
    AUTH --> VAULT
    AGENT --> MEM
    AGENT --> SEC
    SEC --> EX
    EX --> TOOLS
    AGENT --> REDIS
    AGENT --> PG
    MEM --> PG
    AUD --> PG
    EX --> MINIO
    TOOLS --> NOTIF
    AGENT --> NOTIF

    AGENT --> OTEL
    GW --> OTEL
    EX --> OTEL
    SEC --> OTEL
    OTEL --> PROM
    OTEL --> LOKI
    OTEL --> TEMPO
    PROM --> GRAF
    LOKI --> GRAF
    TEMPO --> GRAF
```

## 2. ER diagram (core)

```mermaid
erDiagram
    USERS ||--o{ USER_ROLES : has
    ROLES ||--o{ USER_ROLES : grants
    USERS ||--o{ AGENT_SESSIONS : owns
    AGENT_SESSIONS ||--o{ TASKS : creates
    TASKS ||--o{ TASK_STEPS : contains
    TASK_STEPS ||--o{ APPROVALS : may_require
    TASK_STEPS ||--o{ AUDIT_EVENTS : emits
    USERS ||--o{ APPROVALS : decides
    USERS ||--o{ MEMORY_ITEMS : owns
    AGENT_SESSIONS ||--o{ MEMORY_ITEMS : produces

    USERS {
      uuid id PK
      string email
      string display_name
      string sso_subject
      timestamptz created_at
    }
    ROLES {
      uuid id PK
      string name
      jsonb permissions
    }
    USER_ROLES {
      uuid user_id FK
      uuid role_id FK
    }
    AGENT_SESSIONS {
      uuid id PK
      uuid user_id FK
      string mode
      string active_role
      timestamptz started_at
    }
    TASKS {
      uuid id PK
      uuid session_id FK
      string title
      string status
      jsonb plan
      timestamptz created_at
    }
    TASK_STEPS {
      uuid id PK
      uuid task_id FK
      int idx
      string action
      jsonb args
      string status
      string risk_level
      int risk_score
      jsonb result
    }
    APPROVALS {
      uuid id PK
      uuid step_id FK
      uuid requested_by FK
      uuid approved_by FK
      string decision
      jsonb diff_preview
      timestamptz decided_at
    }
    AUDIT_EVENTS {
      uuid id PK
      uuid task_step_id FK
      string actor
      string action
      jsonb payload
      string prev_hash
      string this_hash
      timestamptz at
    }
    MEMORY_ITEMS {
      uuid id PK
      uuid user_id FK
      uuid session_id FK
      string kind
      text content
      vector embedding
      jsonb metadata
      timestamptz created_at
    }
```

## 3. Deployment topology (prod)

- 3-AZ Kubernetes cluster.
- Ingress: NGINX or Istio Gateway with WAF.
- All services as Deployments with HPA. Agent-service uses StatefulSet for sticky session per task.
- Postgres on managed service (Cloud SQL / RDS) with read replica.
- Vault on dedicated namespace, sealed.
- Otel Collector as DaemonSet.

## 4. Tenancy

- Single-tenant at v1; the schema includes `tenant_id` on every row to enable multi-tenant later.
- Row-level security policies in Postgres scope every query to the JWT's tenant.
