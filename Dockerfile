# syntax=docker/dockerfile:1
# Slim Semicolons image (default): external Postgres + Redis, Alpine-based, no PyTorch.
# `sentence-transformers` is omitted so memory-service uses OpenAI/hash embed paths only.
#
# A full multi-service Python stack (FastAPI, numpy, connectors, OTel, etc.) cannot fit in
# a ~100 MB image; use `docker images` after build to see actual size. For self-contained
# Postgres + Redis + pgvector compile, use Dockerfile.embedded (multi-GB).
#
# Build:  docker build -t hap-semicolons .
# Run:    docker run --rm -p 8000:8000 \
#            -e POSTGRES_HOST=host.docker.internal -e POSTGRES_USER=hap \
#            -e POSTGRES_PASSWORD=hap -e POSTGRES_DB=hap \
#            -e REDIS_HOST=host.docker.internal -e REDIS_PORT=6379 \
#            -e HAP_INTERNAL_JWT_SECRET=change-me hap-semicolons
#
# Optional: HAP_SKIP_DB_INIT_SQL=1 if db/init/*.sql was applied once already.

# --- Frontend (same-origin `/api` via nginx) ---
FROM node:20-alpine AS frontend_build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm install --no-audit --no-fund
COPY frontend .
ENV VITE_USE_RELATIVE_API=1
RUN npm run build

# --- Python deps (discarded except /opt/venv) ---
FROM python:3.11-alpine AS pybuilder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apk add --no-cache \
    cargo \
    gcc \
    g++ \
    git \
    linux-headers \
    musl-dev \
    libffi-dev \
    openssl-dev \
    libsodium-dev \
    postgresql16-dev

WORKDIR /w
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY shared/python /w/shared/python
RUN pip install --no-cache-dir -e /w/shared/python/hap_shared

COPY api-gateway/requirements.txt /tmp/req/api-gateway.txt
COPY services/auth-service/requirements.txt /tmp/req/auth-service.txt
COPY services/agent-service/requirements.txt /tmp/req/agent-service.txt
COPY services/execution-service/requirements.txt /tmp/req/execution-service.txt
COPY services/security-service/requirements.txt /tmp/req/security-service.txt
COPY services/memory-service/requirements.txt /tmp/req/memory-service.txt
COPY services/voice-service/requirements.txt /tmp/req/voice-service.txt
COPY services/audit-service/requirements.txt /tmp/req/audit-service.txt
COPY services/notification-service/requirements.txt /tmp/req/notification-service.txt
COPY services/tool-connector-service/requirements.txt /tmp/req/tool-connector-service.txt

RUN set -eux; \
  cat /tmp/req/*.txt \
    | sed '/^[[:space:]]*#/d;/^$/d' \
    | grep -vi '^sentence-transformers' \
    | sort -u > /tmp/all.txt; \
  pip install --no-cache-dir -r /tmp/all.txt; \
  rm -rf /tmp/req /tmp/all.txt /root/.cache /tmp/*

# --- Runtime ---
FROM python:3.11-alpine

ENV HAP_EMBEDDED_DB=0 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHON_BIN=/opt/venv/bin/python

RUN apk add --no-cache \
    nginx \
    dumb-init \
    curl \
    bash \
    libpq \
    libstdc++ \
    postgresql16-client

COPY --from=pybuilder /opt/venv /opt/venv

WORKDIR /app
COPY . /app
COPY --from=frontend_build /app/frontend/dist /usr/share/nginx/html

COPY scripts/semicolons/entrypoint.sh /entrypoint.sh
COPY scripts/semicolons/nginx.conf /etc/nginx/http.d/default.conf
RUN chmod +x /entrypoint.sh \
    && mkdir -p /run/nginx \
    && rm -f /etc/nginx/http.d/default.conf.orig 2>/dev/null || true

EXPOSE 8000

ENTRYPOINT ["/usr/bin/dumb-init", "--", "/entrypoint.sh"]
