SHELL := /bin/bash
# Use Podman:  export CONTAINER_RUNTIME=podman   or   make up CONTAINER_RUNTIME=podman
CONTAINER_RUNTIME ?= docker
COMPOSE := $(CONTAINER_RUNTIME) compose -f docker-compose.yml --env-file infrastructure/docker/.env
# Override if only python3 is available:  make PYTHON=python3 up
PYTHON ?= python

.PHONY: help help-bridge up up-no-bridge down logs ps restart build pytest fmt lint typecheck \
        frontend-dev backend-dev migrate seed clean \
        integration integration-fast e2e e2e-headed e2e-install

help:
	@echo "Targets:"
	@echo "  up               - requires infrastructure/docker/.env; pip install bridge deps, ensure bridge, compose up -d"
	@echo "  up-no-bridge     - compose up only (no host bridge); CONTAINER_RUNTIME=docker|podman"
	@echo "  help-bridge      - prerequisites for the host bridge step run by \`make up\`"
	@echo "  down             - stop the stack"
	@echo "  logs             - tail logs for all services"
	@echo "  ps               - list running services"
	@echo "  build            - (re)build all images"
	@echo "  migrate          - run Alembic migrations (docker compose up runs db-migrate first)"
	@echo "  seed             - seed dev data"
	@echo "  pytest           - run all per-service unit tests"
	@echo "  integration      - run cross-service integration tests against the running stack"
	@echo "  integration-fast - integration suite, skipping the @slow tests"
	@echo "  e2e              - run Playwright UI tests against the running frontend"
	@echo "  e2e-install      - install Playwright + browsers (one-time)"
	@echo "  fmt              - run ruff format + black"
	@echo "  lint             - run ruff check + mypy"
	@echo "  frontend-dev     - run frontend dev server"
	@echo "  clean            - remove volumes (DESTRUCTIVE)"
	@echo "  (HAP_SKIP_DESKTOP_BRIDGE=1 make up  skips pip + bridge; compose still runs if .env exists)"

help-bridge:
	@echo "What \`make up\` automates (host bridge path, unless HAP_SKIP_DESKTOP_BRIDGE=1):"
	@echo "  - infrastructure/docker/.env must already exist (see .env.example)."
	@echo "  - pip install -r contrib/desktop-bridge/requirements.txt (quiet)."
	@echo "  - scripts/ensure_desktop_bridge.py --prefer-docker-reachable (starts bridge; may write"
	@echo "    DESKTOP_BRIDGE_TOKEN into .env when using non-loopback bind)."
	@echo "You still need on the host:"
	@echo "  - \`$(PYTHON)\` on PATH (override: make PYTHON=python3 up)"
	@echo "  - $(CONTAINER_RUNTIME) + Compose v2 (docker compose / podman compose); host.docker.internal (or compose extra_hosts) to reach this host"
	@echo "  - Firewall allowing DESKTOP_BRIDGE_PORT (default 18795) from Docker to host"
	@echo "Skip bridge: HAP_SKIP_DESKTOP_BRIDGE=1 make up   or   make up-no-bridge"

up:
	@command -v $(CONTAINER_RUNTIME) >/dev/null 2>&1 || { echo "make up: $(CONTAINER_RUNTIME) not found on PATH"; exit 1; }
	@$(CONTAINER_RUNTIME) compose version >/dev/null 2>&1 || { echo "make up: need Compose v2 ($(CONTAINER_RUNTIME) compose version)"; exit 1; }
	@test -f infrastructure/docker/.env || { echo "make up: infrastructure/docker/.env missing — add and configure it before make up (see infrastructure/docker/.env.example)"; exit 1; }
ifeq ($(HAP_SKIP_DESKTOP_BRIDGE),1)
	@echo "make up: skipping desktop bridge (HAP_SKIP_DESKTOP_BRIDGE=1)"
else
	@echo "make up: pip install desktop-bridge requirements..."
	@$(PYTHON) -m pip install -q -r contrib/desktop-bridge/requirements.txt
	@$(PYTHON) scripts/ensure_desktop_bridge.py --env-file infrastructure/docker/.env --prefer-docker-reachable
endif
	$(COMPOSE) up -d

up-no-bridge:
	@command -v $(CONTAINER_RUNTIME) >/dev/null 2>&1 || { echo "make up-no-bridge: $(CONTAINER_RUNTIME) not found on PATH"; exit 1; }
	@$(CONTAINER_RUNTIME) compose version >/dev/null 2>&1 || { echo "make up-no-bridge: need Compose v2"; exit 1; }
	@test -f infrastructure/docker/.env || { echo "make up-no-bridge: infrastructure/docker/.env missing — add and configure it before make up (see infrastructure/docker/.env.example)"; exit 1; }
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

restart: down up

logs:
	$(COMPOSE) logs -f --tail=200

ps:
	$(COMPOSE) ps

build:
	$(COMPOSE) build

migrate:
	$(COMPOSE) run --rm auth-service alembic upgrade head
	$(COMPOSE) run --rm agent-service alembic upgrade head
	$(COMPOSE) run --rm memory-service alembic upgrade head
	$(COMPOSE) run --rm audit-service alembic upgrade head

seed:
	$(COMPOSE) run --rm auth-service python -m app.scripts.seed

pytest:
	$(COMPOSE) run --rm auth-service pytest -q
	$(COMPOSE) run --rm agent-service pytest -q
	$(COMPOSE) run --rm execution-service pytest -q
	$(COMPOSE) run --rm security-service pytest -q
	$(COMPOSE) run --rm memory-service pytest -q

# ── Phase 16: cross-service integration + UI e2e ─────────────────────────
# These talk to a running stack via the gateway/frontend. Bring it up first
# with `make up` (and give it ~30s to settle).
integration:
	pip install -r tests/integration/requirements.txt
	HAP_TEST_GATEWAY_URL=$${HAP_TEST_GATEWAY_URL:-http://localhost:8000} \
	HAP_TEST_WS_URL=$${HAP_TEST_WS_URL:-ws://localhost:8000} \
	pytest -q tests/integration

integration-fast:
	pip install -r tests/integration/requirements.txt
	HAP_TEST_GATEWAY_URL=$${HAP_TEST_GATEWAY_URL:-http://localhost:8000} \
	HAP_TEST_WS_URL=$${HAP_TEST_WS_URL:-ws://localhost:8000} \
	pytest -q tests/integration -m "not slow"

e2e-install:
	cd tests/e2e && npm install && npx playwright install --with-deps chromium

e2e:
	cd tests/e2e && \
	HAP_E2E_FRONTEND_URL=$${HAP_E2E_FRONTEND_URL:-http://localhost:8080} \
	npm test

e2e-headed:
	cd tests/e2e && \
	HAP_E2E_FRONTEND_URL=$${HAP_E2E_FRONTEND_URL:-http://localhost:8080} \
	npm run test:headed

fmt:
	ruff format .
	ruff check --fix .

lint:
	ruff check .
	mypy services shared

frontend-dev:
	cd frontend && npm run dev

clean:
	$(COMPOSE) down -v
