# Cross-service tests

This folder hosts integration and end-to-end tests that span multiple services
(spinning up the docker-compose stack and exercising real flows).

Per-service unit tests live alongside their service in `services/<svc>/tests/`.

## Layout

```
tests/
├── integration/      # pytest, talks to a running compose stack via the gateway
│   ├── conftest.py   # API client, WS client, service-up wait, dev tokens
│   ├── pytest.ini    # local config (asyncio_mode=auto, custom markers)
│   ├── requirements.txt
│   └── test_*.py     # one file per cross-cutting flow
├── e2e/              # Playwright UI scenarios
│   ├── playwright.config.ts
│   ├── tests/        # *.spec.ts
│   └── package.json
├── security/         # abuse cases (prompt injection, ticket replay, sandbox escape attempts)
└── load/             # k6/Locust shapes for the gateway and agent-service
```

## Running

### Integration suite

```bash
make up                           # bring up the compose stack
sleep 30                          # let migrations + seeds settle
make integration                  # full suite (includes @slow flows)
make integration-fast             # same suite, skips the @slow tests
```

Override the gateway URL if you're targeting a remote stack:

```bash
HAP_TEST_GATEWAY_URL=https://hap.staging.example.com \
HAP_TEST_WS_URL=wss://hap.staging.example.com \
pytest -q tests/integration -m "not slow"
```

The suite uses the `dev.<user>.<role>` token shortcut (`HAP_ENV=dev` only) so
it does NOT need a fully-configured Keycloak realm.

### Playwright e2e

```bash
make up
make e2e-install                  # one-time: install Playwright + browsers
make e2e                          # headless run
make e2e-headed                   # watch the browser
```

To target a different frontend:

```bash
HAP_E2E_FRONTEND_URL=http://staging.example.com:8080 make e2e
```

## Skip markers

Integration tests can declare environmental requirements so a partially-up
stack still surfaces useful results:

| marker               | skips when                                        |
|----------------------|---------------------------------------------------|
| `requires_vault`     | `VAULT_ADDR` / `VAULT_TOKEN` are unset            |
| `requires_keycloak`  | The full OIDC dance is needed (not the dev token) |
| `requires_ollama`    | Local Ollama LLM is not reachable                 |
| `requires_redis`     | Redis-only flows (cache TTL, denylist persistence)|
| `slow`               | Multi-second flows (orchestrator drives, kill_all)|

`make integration-fast` deselects `slow`. CI's `integration` job runs the same
fast lane against the compose stack on every PR; the `slow` lane is opt-in.
