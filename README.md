# Humanoid AI Operating Agent (HAOA)

> An enterprise-grade, on-screen humanoid AI assistant that behaves like a real software engineer + enterprise assistant. Listens, talks, plans, executes — safely.

Built like Jarvis × Devin × Cursor × AutoGPT × Copilot, with hard guardrails, RBAC, multi-agent orchestration, and full observability.

---

## 1. What this is

A modular, dockerized, microservice platform with:

- **Humanoid desktop UI** (React + Three.js + Framer Motion) — animated avatar, voice waveform, command center, draggable floating mode.
- **Voice loop** — STT (Whisper / Deepgram), TTS (ElevenLabs / Coqui / pyttsx3), wake-word, barge-in.
- **Multi-agent orchestrator** (LangGraph) — Engineering / QA / DevOps / Scrum / HR / Architect / Support / PM / Personal Assistant agents.
- **Safe execution engine** — sandboxed tool layer with command classification, risk scoring, and human-in-the-loop approvals before any destructive action.
- **Tool connector plugins** — GitHub, GitLab, Jira, Jenkins, SonarQube, Docker, K8s, AWS/GCP/Azure, Terraform, Slack/Teams, Confluence/Notion.
- **Memory** — episodic + semantic + task + conversational, on Postgres + `pgvector`.
- **Security** — OAuth2/OIDC (Keycloak), JWT, RBAC, Vault for secrets, audit trail, zero-trust mTLS between services.
- **Observability** — OpenTelemetry, Prometheus, Grafana, structured JSON logs, agent reasoning traces.

---

## 2. High-level architecture

```
                 ┌──────────────────────────────────────────────┐
                 │              Frontend (React/R3F)            │
                 │  Humanoid avatar · Command center · Voice UI │
                 └──────────────┬─────────────────┬─────────────┘
                                │ HTTPS/WSS       │ WebRTC
                                ▼                 ▼
                        ┌──────────────────────────────┐
                        │        API Gateway           │  ← OAuth2/JWT, rate limit, mTLS
                        └──────┬───────────────┬───────┘
              ┌────────────────┼───────┬───────┼─────────────────┐
              ▼                ▼       ▼       ▼                 ▼
        ┌──────────┐    ┌──────────┐ ┌──────┐ ┌──────────┐  ┌──────────┐
        │ Auth Svc │    │ Agent    │ │Voice │ │ Memory   │  │ Audit    │
        │(Keycloak │    │Orchestr. │ │ Svc  │ │ Service  │  │ Service  │
        │ proxy)   │    │(LangGraph│ │STT/TTS│(pgvector)│  │          │
        └────┬─────┘    └────┬─────┘ └──────┘ └──────────┘  └──────────┘
             │               │
             │               ▼
             │      ┌──────────────────┐      ┌────────────────────┐
             │      │ Security Service │◄────►│ Execution Service  │
             │      │ Policy/Approval/ │      │ Sandboxed tools:   │
             │      │ Risk Scoring     │      │ git/sh/k8s/docker  │
             │      └──────────────────┘      └─────────┬──────────┘
             │                                          │
             │                              ┌───────────▼────────────┐
             │                              │ Tool Connector Service │
             │                              │ GitHub/Jira/Slack/...  │
             │                              └────────────────────────┘
             ▼
     ┌─────────────────┐    ┌─────────┐    ┌────────────┐
     │ Postgres+pgvect │    │ Redis   │    │  Vault     │
     └─────────────────┘    └─────────┘    └────────────┘
```

Detailed diagrams (mermaid sequence, ER, threat model) live in [`docs/`](./docs).

---

## 3. Repo layout

```
humanoid-agent-platform/
├── Dockerfile                     # Semicolons slim image (external DB/Redis; port 8000)
├── Dockerfile.embedded            # Semicolons all-in-one (Postgres+Redis in image; very large)
├── docker-compose.yml             # local dev stack (Compose v2)
├── frontend/                      # React + Vite + TS + Tailwind + R3F
├── api-gateway/                   # FastAPI gateway
├── services/
│   ├── auth-service/              # OAuth2/OIDC + RBAC
│   ├── agent-service/             # LangGraph multi-agent orchestrator
│   ├── execution-service/         # Sandboxed tool runner
│   ├── memory-service/            # pgvector RAG + memory tiers
│   ├── voice-service/             # STT/TTS streaming
│   ├── audit-service/             # Append-only audit log
│   ├── security-service/          # Policy / approval / risk engine
│   ├── tool-connector-service/    # Pluggable connectors (GitHub, Jira, K8s,...)
│   └── notification-service/      # Email / Slack / Teams notifications
├── shared/
│   └── python/hap_shared/         # Shared Python lib (logging, auth, schemas, OTel)
├── infrastructure/
│   ├── docker/                    # per-service Dockerfiles, observability configs, .env templates
│   ├── kubernetes/                # K8s manifests
│   ├── helm/                      # Helm chart
│   └── terraform/                 # Cloud infra
├── db/
│   ├── init/                      # SQL bootstrap
│   └── migrations/                # Alembic migrations
├── docs/
│   ├── ARCHITECTURE.md
│   ├── HLD.md
│   ├── LLD.md
│   ├── SECURITY.md
│   ├── THREAT_MODEL.md
│   ├── RBAC.md
│   ├── APPROVAL_FRAMEWORK.md
│   └── diagrams/
├── scripts/                       # dev helpers (e.g. ensure_desktop_bridge.py)
├── contrib/
│   └── desktop-bridge/            # host HTTP bridge for Desktop / browser / Explorer (Agent task)
├── tests/                         # cross-service integration & e2e
└── .github/workflows/             # CI/CD
```

---

## 4. Quickstart (local dev)

### 4.1 Environment and compose

**`infrastructure/docker/.env`** must already exist and be configured before **`make up`**; Make never copies **`infrastructure/docker/.env.example`** into **`.env`**. New clones usually create **`.env`** once outside of Make (for example by copying from **`.env.example`** and editing).

```bash
make up
```

Unless `HAP_SKIP_DESKTOP_BRIDGE=1`, **`make up`** checks **Docker or Podman** / **Compose v2**, runs **`pip install`** for **`contrib/desktop-bridge/requirements.txt`**, then **`scripts/ensure_desktop_bridge.py --prefer-docker-reachable`** (starts the host bridge; may write **`DESKTOP_BRIDGE_TOKEN`** into your existing **`.env`**), then compose **`up -d`** (runtime from **`CONTAINER_RUNTIME`**, default **`docker`**). Compose includes a one-shot **`db-migrate`** service so Alembic runs for auth, agent, memory, and audit services **before** API workers start. Host-side details: **`make help-bridge`**.

| Command | Purpose |
|---------|---------|
| `make up` | Requires `.env`; `pip install` bridge deps, ensure bridge, compose `up -d` (`CONTAINER_RUNTIME`, default `docker`) |
| `make up-no-bridge` | Requires `.env`; compose `up -d` only (no host bridge) |
| `HAP_SKIP_DESKTOP_BRIDGE=1 make up` | Skip pip + bridge ensure; runtime checks and compose still run (`.env` required) |
| `make down` | Stop the stack |
| `make restart` | `make down` then `make up` |
| `make migrate` | Re-run Alembic migrations manually (usually unnecessary after `make up`) |

On **Windows** without GNU Make, use **`infrastructure/docker/Start-HapWithBridge.ps1`** (defaults to Docker; set **`HAP_CONTAINER_RUNTIME=podman`** for Podman). **`infrastructure/docker/.env`** must exist; set **`HAP_SKIP_DESKTOP_BRIDGE=1`** to skip pip and the bridge step (same as Make). With **GNU Make** and Podman, **WSL** or **Git Bash** is typical if `podman` is not on Windows `PATH`.

Plain `docker compose up -d` from the repo root still needs **`infrastructure/docker/.env`** on disk; Postgres and Keycloak read it via **`env_file`** (no `--env-file` flag required for those services). Python services were already wired the same way.

Plain `docker compose -f docker-compose.yml ...` or `podman compose` with the same flags works but does **not** start the desktop bridge; use it when you do not need `connector:desktop.*` from containers.

### Podman

Use **`docker-compose.yml`** at the repo root and **`infrastructure/docker/.env`**. From the repo root (GNU Make):

```bash
export CONTAINER_RUNTIME=podman
make up
```

One-shot: `make up CONTAINER_RUNTIME=podman`. Requires **Podman with Compose v2** (`podman compose version`).

**Container API socket (Docker tools in execution-service / tool-connector-service):** the compose file bind-mounts **`${HAP_CONTAINER_ENGINE_SOCKET:-/var/run/docker.sock}`** on the host to `/var/run/docker.sock` in those services. For **rootless Podman on Linux**, set in `.env` for example `HAP_CONTAINER_ENGINE_SOCKET=/run/user/1000/podman/podman.sock` (replace `1000` with your UID from `id -u`) and keep **`DOCKER_HOST=unix:///var/run/docker.sock`**. Podman exposes a Docker-compatible API on that socket.

**Desktop bridge:** unchanged — containers use `host.docker.internal` (already in compose via `extra_hosts` for tool-connector). If your Podman build does not resolve it, add a host record or set **`DESKTOP_BRIDGE_URL`** in `.env` to a reachable host URL.

**SELinux (Fedora/RHEL):** if bind mounts are denied, use richer volume options (for example `:Z` on bind paths) per your distro docs; the stock compose file does not add SELinux flags.

### 4.2 Desktop bridge (host)

Agent tasks that touch your real machine (folders under your profile, opening a browser, etc.) go through **`contrib/desktop-bridge`**: a small FastAPI/uvicorn app on the host, reached from Docker as `http://host.docker.internal:18795` (`DESKTOP_BRIDGE_URL` on **tool-connector-service**).

- The bridge launcher (`scripts/ensure_desktop_bridge.py`, invoked by `make up`) passes **`--prefer-docker-reachable`**, which defaults **`DESKTOP_BRIDGE_HOST`** to **`0.0.0.0`** so containers can reach the host. If **`DESKTOP_BRIDGE_TOKEN`** is missing from `infrastructure/docker/.env` for that bind mode, the script generates `secrets.token_urlsafe(32)` and **writes it into the same `.env`** so Compose and the bridge stay aligned.
- Install bridge deps once: `pip install -r contrib/desktop-bridge/requirements.txt`
- The bridge process survives `make down`; stop it by freeing port **18795** on the host if needed.

### 4.3 URLs after `make up`

```text
Frontend:        http://localhost:8080
API Gateway:     http://localhost:8000/docs
Keycloak:        http://localhost:8081
```

Observability (Grafana, Prometheus, OpenTelemetry collector), Vault, MinIO, **voice-service**, and **notification-service** are not part of the default `docker-compose.yml` stack; add them back locally if you need those features.

### 4.4 Semicolons (single-container deployment)

Some internal pipelines (for example **Semicolons**) allow **only one container per application**, built from a **single `Dockerfile` at the repository root**, with the process listening on **port 8000**. **Docker Compose and multi-container apps are not supported** there. Teams can typically register **up to two applications** in that system—this repository’s single image counts as **one** application; a second app would be a **separate** repo or image if you need another deployment slot.

This repo matches that model as follows:

| Concern | Approach |
|--------|----------|
| **One image (default)** | Root [`Dockerfile`](./Dockerfile): **Alpine** runtime, **external** Postgres + Redis (`HAP_EMBEDDED_DB=0`), multi-stage Vite build (`VITE_USE_RELATIVE_API=1`), **nginx** on **8000**, merged Python deps **excluding `sentence-transformers`** (avoids PyTorch; memory uses OpenAI / hash embed paths). |
| **One image (self-contained)** | [`Dockerfile.embedded`](./Dockerfile.embedded): Debian + **embedded** Postgres 16 (with **pgvector** built in-cluster), Redis, nginx, Docker CLI — **very large** (multi‑GB). Set **`HAP_EMBEDDED_DB=1`** (default in that image). |
| **Port 8000** | nginx listens on **8000** and proxies **`/api/`** to the API gateway; the SPA is served from the same origin. |
| **Local dev** | Keep using [`docker-compose.yml`](./docker-compose.yml) and **`make up`** (multi-container, different ports—see §4.3). Compose is **not** used by Semicolons. |

**Image size:** a **strict &lt;100 MB** image is **not realistic** for this product: multiple FastAPI services, numpy, connector SDKs, OpenTelemetry, Alembic, and the rest still add up to **hundreds of MB** even after the changes above. The default Dockerfile is the **smallest practical** single image we can ship while keeping the full gateway + core services. For an exact number, run `docker images` after `docker build`. If you truly need a **sub‑100 MB** artifact, the usual approach is a **different** deliverable (for example **static UI only** + APIs hosted elsewhere), not this monolith.

**Build and run (slim / external databases):**

```bash
docker build -t hap-semicolons .
docker run --rm -p 8000:8000 \
  -e POSTGRES_HOST=<your-postgres-host> \
  -e POSTGRES_USER=hap -e POSTGRES_PASSWORD=hap -e POSTGRES_DB=hap \
  -e REDIS_HOST=<your-redis-host> -e REDIS_PORT=6379 \
  -e HAP_INTERNAL_JWT_SECRET=change-me \
  -e OPENAI_API_KEY=... \
  hap-semicolons
```

Your Postgres instance must provide the **`vector`** extension (pgvector) for **memory-service**. On first deploy, `db/init/*.sql` runs against that database; set **`HAP_SKIP_DB_INIT_SQL=1`** on later restarts if those scripts are no longer idempotent for your environment.

**Build and run (embedded Postgres + Redis, large image):**

```bash
docker build -f Dockerfile.embedded -t hap-semicolons-embedded .
docker run --rm -p 8000:8000 \
  -e POSTGRES_USER=hap -e POSTGRES_PASSWORD=hap -e POSTGRES_DB=hap \
  -e HAP_INTERNAL_JWT_SECRET=change-me \
  -e OPENAI_API_KEY=... \
  hap-semicolons-embedded
```

Then open **`http://localhost:8000`** (UI + `/api/...` on the same host and port). Align other service env vars with [`infrastructure/docker/.env.example`](./infrastructure/docker/.env.example) as needed (OIDC, tool connectors, etc.).

**Not included in this single image:** **voice-service** and **notification-service** are not started; default upstream URLs point at a closed port unless you override **`VOICE_SERVICE_URL`** / **`NOTIFICATION_SERVICE_URL`**. The **desktop bridge** is a host process in the Compose workflow; from this all-in-one container, `connector:desktop.*` paths need a reachable **`DESKTOP_BRIDGE_URL`** (or equivalent) if you use those tools.

---

## 5. Approval framework (mandatory read)

The agent operates in one of three modes:

| Mode               | Behavior                                                                 |
|--------------------|--------------------------------------------------------------------------|
| **Auto**           | Only safe **read-only** actions execute without prompting.               |
| **Assisted**       | Agent proposes a plan; user accepts/rejects each step.                   |
| **Manual approval**| Every classified-as-risky action **pauses** until the user approves.    |

A command is risk-scored (0–100) by the **Security Service** and tagged `safe | caution | destructive | irreversible`. Anything above the configured threshold is force-routed through the approval queue. In the web UI, **destructive** and **irreversible** steps use a **press-and-hold** approve control (not a single click); keep the primary button down until the progress bar completes or release after the hold duration—see the modal copy on screen.

See [`docs/APPROVAL_FRAMEWORK.md`](./docs/APPROVAL_FRAMEWORK.md).

---

## 6. Roles (RBAC)

`admin · developer · qa · devops · manager · scrum_master · hr · readonly`

See [`docs/RBAC.md`](./docs/RBAC.md).

---

## 7. License & ownership

Internal / proprietary. Threat model and RBAC matrix are reviewed quarterly.
