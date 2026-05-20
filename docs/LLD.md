# Low-Level Design (LLD)

Per-service module breakdown. Every service follows the same hexagonal layout:

```
service-name/
├── app/
│   ├── domain/          # pure business types & rules (no I/O)
│   ├── application/     # use cases / orchestrators
│   ├── adapters/
│   │   ├── inbound/     # FastAPI routers, WS handlers
│   │   └── outbound/    # DB repos, HTTP clients, queues
│   ├── config.py
│   ├── deps.py          # FastAPI dependency wiring
│   └── main.py
├── tests/
├── pyproject.toml
└── Dockerfile
```

## 1. agent-service

- `domain/agents/`: `EngineerAgent`, `QAAgent`, `DevOpsAgent`, `ScrumMasterAgent`, `HRAgent`, `ArchitectAgent`, `SupportAgent`, `PMAgent`, `AssistantAgent`. Each implements `BaseAgent.plan(goal) -> Plan` and `BaseAgent.handle_step(step, ctx) -> StepResult`.
- `domain/graph.py`: LangGraph state machine — nodes: `intake → router → planner → step_executor → critic → summarizer`. `step_executor` calls security-service before any tool; on `risk >= threshold` it transitions to `awaiting_approval`.
- `application/orchestrator.py`: `Orchestrator.run(session_id, goal)` — main entrypoint. Streams events to the gateway over Redis pub/sub.
- `adapters/outbound/llm/`: `OpenAIProvider`, `AnthropicProvider`, `OllamaProvider`, `HuggingFaceProvider`. All implement `LLMProvider.complete(messages, tools=None) -> Completion`.
- `adapters/outbound/memory_client.py`: typed httpx client to memory-service.
- `adapters/inbound/api.py`: `POST /sessions`, `POST /sessions/{id}/messages`, `GET /sessions/{id}/events` (SSE).

## 2. security-service

- `domain/risk.py`: `Classifier` rules + ML-augmented scoring → `RiskAssessment(level, score, reasons)`.
- `domain/policies/`: OPA Rego bundles loaded at startup; hot-reload on SIGHUP.
- `application/approval_queue.py`: queues approvals in Postgres, emits WS event to UI, signs an `ExecutionTicket` (Ed25519) when approved.
- Risk rules considered:
  - Verbs: `delete`, `drop`, `truncate`, `rm -rf`, `force push`, `kubectl delete`, `terraform destroy`, `aws s3 rb`, `helm uninstall`.
  - Targets: namespace=`prod`, env=`production`, branch=`main`/`master` with force flag.
  - Scope of blast radius (count of resources, recursive flag).
  - Reversibility (does the tool support undo?).
- Output: `risk_level ∈ {safe, caution, destructive, irreversible}`, `risk_score ∈ [0,100]`.

## 3. execution-service

- `domain/tools/`: thin Python wrappers per tool (`ShellTool`, `GitTool`, `DockerTool`, `KubectlTool`, `BrowserTool`).
- Every tool runs inside a sandbox: Linux → Firejail or gVisor; Windows dev → Docker container with read-only mounts and dropped capabilities.
- Each invocation requires a verifiable `ExecutionTicket` from security-service. Replay-safe via nonce + 60s TTL.
- Streams stdout/stderr over WebSocket so the UI can render a live terminal.

## 4. memory-service

- 4 memory tiers, all in Postgres with `pgvector`:
  - `episodic` — what happened (per task, time-ordered)
  - `semantic` — facts about repos, services, infra
  - `task` — playbooks the agent has learned
  - `conversation` — recent dialogue window
- Embedder: `bge-large-en-v1.5` via sentence-transformers; pluggable to OpenAI embeddings.
- API: `POST /index`, `POST /search`, `POST /forget`, `GET /timeline?user_id=...`.

## 5. voice-service

- STT: `faster-whisper` streaming with VAD (silero); pluggable Deepgram.
- TTS: Coqui-TTS local; pluggable ElevenLabs cloud. Output 16kHz PCM frames + viseme timeline for lip sync.
- Wake word: openWakeWord, customizable per user.
- Barge-in: detect user speech during TTS playback, send `cancel_speech` event.
- WS endpoints: `/ws/stt`, `/ws/tts`.

## 6. auth-service

- OIDC PKCE flow against Keycloak. Token introspection cached in Redis with 30s TTL.
- Issues short-lived (5 min) internal-JWT for service-to-service calls; signed with key fetched from Vault.
- Resolves Keycloak roles → app permissions via `permissions.yaml`.

## 7. api-gateway

- Routes by prefix (`/api/auth/*`, `/api/agent/*`, ...).
- Middlewares (order): `RequestIDMiddleware`, `OTelMiddleware`, `RateLimitMiddleware` (slowapi, Redis), `AuthMiddleware`, `TenantMiddleware`.
- Streams SSE/WS upstream from agent-service and voice-service to clients.

## 8. audit-service

- Append-only `audit_events` table. Each row carries `prev_hash` and `this_hash = sha256(prev_hash || canonical_json(payload))` — tamper-evident chain.
- Daily Merkle root export to MinIO for offline integrity audits.

## 9. tool-connector-service

- Plugin loader: discovers entrypoints under `connectors/`. Each plugin exposes:
  ```python
  class Connector(Protocol):
      name: str
      capabilities: list[Capability]
      def list_actions(self) -> list[ActionSpec]: ...
      def execute(self, action: str, args: dict, ctx: ExecCtx) -> ActionResult: ...
  ```
- Out-of-the-box: `github`, `gitlab`, `jira`, `jenkins`, `sonarqube`, `slack`, `teams`, `kubectl`, `docker`, `aws`, `terraform`, `confluence`, `notion`, `gdrive`.
- Secrets fetched per-request from Vault using the caller's identity (no static creds in env).

## 10. frontend

- `src/avatar/` — R3F humanoid: idle blink/breathe, talking with viseme-driven blendshapes.
- `src/components/CommandCenter/` — task graph (react-flow), live logs, terminal (xterm.js), Jira/Git panels.
- `src/voice/` — WebRTC capture, VAD, WS to voice-service.
- State: Zustand. Data: TanStack Query + WS subscriptions.
- Theming: Tailwind, custom design tokens — purple/white glassmorphism.
