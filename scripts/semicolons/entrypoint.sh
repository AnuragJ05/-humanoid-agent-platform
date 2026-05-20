#!/usr/bin/env bash
# Semicolons / single-container: nginx on :8000 + core HAP services.
# HAP_EMBEDDED_DB=1: embedded Postgres + Redis (use Dockerfile.embedded).
# HAP_EMBEDDED_DB=0: external Postgres + Redis (POSTGRES_*, REDIS_*).
set -euo pipefail

export HAP_EMBEDDED_DB="${HAP_EMBEDDED_DB:-0}"

export PGDATA="${PGDATA:-/var/lib/postgresql/hap-data}"
export POSTGRES_HOST="${POSTGRES_HOST:-127.0.0.1}"
export POSTGRES_PORT="${POSTGRES_PORT:-5432}"
export REDIS_HOST="${REDIS_HOST:-127.0.0.1}"
export REDIS_PORT="${REDIS_PORT:-6379}"

GATEWAY_INTERNAL_PORT="${GATEWAY_INTERNAL_PORT:-18080}"

export AUTH_SERVICE_URL="http://127.0.0.1:8001"
export AGENT_SERVICE_URL="http://127.0.0.1:8002"
export EXECUTION_SERVICE_URL="http://127.0.0.1:8003"
export SECURITY_SERVICE_URL="http://127.0.0.1:8004"
export MEMORY_SERVICE_URL="http://127.0.0.1:8005"
export AUDIT_SERVICE_URL="http://127.0.0.1:8007"
export TOOL_CONNECTOR_SERVICE_URL="http://127.0.0.1:8009"
export VOICE_SERVICE_URL="${VOICE_SERVICE_URL:-http://127.0.0.1:9}"
export NOTIFICATION_SERVICE_URL="${NOTIFICATION_SERVICE_URL:-http://127.0.0.1:9}"
export OTEL_EXPORTER_OTLP_ENDPOINT="${OTEL_EXPORTER_OTLP_ENDPOINT:-}"

export HAP_ENV="${HAP_ENV:-dev}"
export HAP_DEV="${HAP_DEV:-0}"

if [[ "${HAP_EMBEDDED_DB}" == "1" ]]; then
  export PATH="/usr/lib/postgresql/16/bin:${PATH}"
fi

mkdir -p /tmp/hap-logs /var/run/postgresql /run/nginx
rm -f /tmp/hap-pids
touch /tmp/hap-pids

log() { echo "[semicolons] $*"; }

start_uv() {
  local name="$1" port="$2" dir="$3"
  log "starting $name on :$port"
  (
    cd "/app/$dir"
    exec uvicorn app.main:app --host 127.0.0.1 --port "$port"
  ) >>"/tmp/hap-logs/${name}.log" 2>&1 &
  echo $! >>/tmp/hap-pids
}

wait_pg_embedded() {
  local i=0
  until su postgres -c "pg_isready -h 127.0.0.1 -p ${POSTGRES_PORT}" >/dev/null 2>&1; do
    i=$((i + 1))
    if [[ "$i" -ge 60 ]]; then log "timeout: postgres"; exit 1; fi
    sleep 1
  done
}

wait_pg_external() {
  local i=0
  until pg_isready -h "${POSTGRES_HOST}" -p "${POSTGRES_PORT}" >/dev/null 2>&1; do
    i=$((i + 1))
    if [[ "$i" -ge 90 ]]; then log "timeout: external postgres (${POSTGRES_HOST}:${POSTGRES_PORT})"; exit 1; fi
    sleep 1
  done
}

wait_redis_embedded() {
  local i=0
  until redis-cli -h "${REDIS_HOST}" -p "${REDIS_PORT}" ping 2>/dev/null | grep -q PONG; do
    i=$((i + 1))
    if [[ "$i" -ge 30 ]]; then log "timeout: redis"; exit 1; fi
    sleep 1
  done
}

wait_redis_external() {
  local py="${PYTHON_BIN:-/opt/venv/bin/python}"
  if [[ ! -x "$py" ]]; then py="python3"; fi
  local i=0
  until "$py" -c "import socket; s=socket.create_connection(('${REDIS_HOST}', int('${REDIS_PORT}')), 2); s.close()" >/dev/null 2>&1; do
    i=$((i + 1))
    if [[ "$i" -ge 60 ]]; then log "timeout: external redis (${REDIS_HOST}:${REDIS_PORT})"; exit 1; fi
    sleep 1
  done
}

wait_http() {
  local url="$1" label="$2"
  local i=0
  until curl -sf "$url" >/dev/null 2>&1; do
    i=$((i + 1))
    if [[ "$i" -ge 90 ]]; then
      log "timeout waiting for $label ($url)"
      exit 1
    fi
    sleep 1
  done
}

init_postgres_embedded() {
  mkdir -p "$PGDATA"
  chown -R postgres:postgres "$PGDATA"

  if [[ ! -f "$PGDATA/PG_VERSION" ]]; then
    log "initdb $PGDATA"
    su postgres -c "initdb -D '$PGDATA' -E UTF8 --locale=C.UTF-8"
    {
      echo "listen_addresses = '127.0.0.1'"
      echo "unix_socket_directories = '/var/run/postgresql'"
    } >>"$PGDATA/postgresql.conf"
    echo "host all all 127.0.0.1/32 trust" >>"$PGDATA/pg_hba.conf"
  fi

  log "starting postgres"
  su postgres -c "pg_ctl -D '$PGDATA' -o '-p ${POSTGRES_PORT}' -w start"
  wait_pg_embedded

  su postgres -c "createuser -h 127.0.0.1 -p ${POSTGRES_PORT} ${POSTGRES_USER}" 2>/dev/null || true
  su postgres -c "psql -h 127.0.0.1 -p ${POSTGRES_PORT} -d postgres -v ON_ERROR_STOP=1 -c \"ALTER ROLE \\\"${POSTGRES_USER}\\\" WITH LOGIN PASSWORD '${POSTGRES_PASSWORD}'\""
  su postgres -c "createdb -h 127.0.0.1 -p ${POSTGRES_PORT} -O \"${POSTGRES_USER}\" \"${POSTGRES_DB}\"" 2>/dev/null || true

  log "running db/init SQL (as postgres)"
  for f in /app/db/init/*.sql; do
    [[ -f "$f" ]] || continue
    log "  -> $(basename "$f")"
    psql -h 127.0.0.1 -p "${POSTGRES_PORT}" -U postgres -d "${POSTGRES_DB}" -v ON_ERROR_STOP=1 -f "$f"
  done
}

init_redis_embedded() {
  log "starting redis"
  redis-server --daemonize yes --bind "${REDIS_HOST}" --port "${REDIS_PORT}"
  wait_redis_embedded
}

run_init_sql_external() {
  export PGPASSWORD="${POSTGRES_PASSWORD}"
  log "running db/init SQL (external postgres)"
  for f in /app/db/init/*.sql; do
    [[ -f "$f" ]] || continue
    log "  -> $(basename "$f")"
    psql -h "${POSTGRES_HOST}" -p "${POSTGRES_PORT}" -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -v ON_ERROR_STOP=1 -f "$f"
  done
}

run_migrations() {
  log "alembic migrations"
  (
    set -e
    cd /app/services/auth-service && alembic upgrade head
    cd /app/services/agent-service && alembic upgrade head
    cd /app/services/memory-service && alembic upgrade head
    cd /app/services/audit-service && alembic upgrade head
  )
}

start_python_services() {
  start_uv auth 8001 services/auth-service
  start_uv agent 8002 services/agent-service
  start_uv execution 8003 services/execution-service
  start_uv security 8004 services/security-service
  start_uv memory 8005 services/memory-service
  start_uv audit 8007 services/audit-service
  start_uv tool-connector 8009 services/tool-connector-service

  wait_http "http://127.0.0.1:8001/healthz" auth-service
  wait_http "http://127.0.0.1:8002/healthz" agent-service
  wait_http "http://127.0.0.1:8003/healthz" execution-service
  wait_http "http://127.0.0.1:8004/healthz" security-service
  wait_http "http://127.0.0.1:8005/healthz" memory-service
  wait_http "http://127.0.0.1:8007/healthz" audit-service
  wait_http "http://127.0.0.1:8009/healthz" tool-connector-service

  start_uv gateway "${GATEWAY_INTERNAL_PORT}" api-gateway
  wait_http "http://127.0.0.1:${GATEWAY_INTERNAL_PORT}/healthz" api-gateway
}

if [[ "${HAP_EMBEDDED_DB}" == "1" ]]; then
  init_postgres_embedded
  init_redis_embedded
else
  wait_pg_external
  wait_redis_external
  if [[ "${HAP_SKIP_DB_INIT_SQL:-0}" != "1" ]]; then
    run_init_sql_external
  fi
fi

run_migrations
start_python_services

rm -f /etc/nginx/sites-enabled/default 2>/dev/null || true

log "starting nginx on :8000"
exec nginx -g "daemon off;"
