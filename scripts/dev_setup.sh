#!/usr/bin/env bash
# Bootstraps a local dev environment for HAP.
set -euo pipefail

if [[ ! -f infrastructure/docker/.env ]]; then
  cp infrastructure/docker/.env.example infrastructure/docker/.env
  echo "Created infrastructure/docker/.env (edit secrets before going to staging/prod)"
fi

echo "Building images..."
docker compose -f docker-compose.yml --env-file infrastructure/docker/.env build

echo "Starting stack..."
docker compose -f docker-compose.yml --env-file infrastructure/docker/.env up -d

echo
echo "URLs:"
echo "  Frontend:   http://localhost:8080"
echo "  Gateway:    http://localhost:8000/docs"
echo "  Keycloak:   http://localhost:8081"
echo "  MinIO/Vault/Grafana/Prometheus and voice/notification services are not started by this compose file."
