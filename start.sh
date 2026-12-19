#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

ALL_SERVICES=(vault db files connectors agents app jinvexa)
ACTION="${1:-up}"
shift || true
SERVICES=("$@")

usage() {
  cat <<'EOF'
Jinvexa Container Lifecycle Manager (targeted updates, zero unnecessary recreates)

Usage:
  ./start.sh                      Start stack without rebuilding/recreating healthy containers
  ./start.sh up [svc...]          Start all or specific service(s)
  ./start.sh build [svc...]       Rebuild & update ONLY specified service(s) (--no-deps)
  ./start.sh restart [svc...]     Restart service(s) without rebuild/recreate (e.g. Vault change)
  ./start.sh recreate [svc...]    Force-recreate service(s) (e.g. docker-compose.yml change)
  ./start.sh status               Show container health & ports
  ./start.sh logs <svc>           Tail logs for a specific service
  ./start.sh help                 Show this guide

Common Scenarios:
  - Daily startup:            ./start.sh
  - Updated Agents code:      ./start.sh build agents
  - Updated Connectors code:  ./start.sh build connectors
  - Updated App FastAPI:      ./start.sh build app
  - Updated Web UI:           ./start.sh build jinvexa
  - Updated Vault secrets:    ./start.sh restart connectors agents app
  - Changed Compose config:   ./start.sh recreate <service>

Services: vault, db, files, connectors, agents, app, jinvexa
EOF
}

wait_healthy() {
  echo ""
  echo "Waiting for target container(s) to become healthy..."
  for svc in "$@"; do
    cid=$(docker compose ps -q "$svc" 2>/dev/null || true)
    if [ -z "$cid" ]; then
      echo "  [WARN] Container for service '$svc' is not running."
      continue
    fi
    for i in $(seq 1 40); do
      status=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || echo "starting")
      if [ "$status" = "healthy" ] || [ "$status" = "running" ]; then
        echo "  [OK] $svc is $status"
        break
      fi
      if [ "$i" -eq 40 ]; then
        echo "  [WARN] $svc status is '$status'"
      fi
      sleep 2
    done
  done
}

contains_service() {
  local needle="$1"
  for s in "${ALL_SERVICES[@]}"; do
    if [ "$s" = "$needle" ]; then return 0; fi
  done
  return 1
}

if [[ "$ACTION" =~ ^(up|build|recreate)$ ]]; then
  if [ ${#SERVICES[@]} -eq 0 ] || printf '%s\n' "${SERVICES[@]}" | grep -qx "jinvexa"; then
    if [ ! -f "./Jinvexa/Dockerfile" ]; then
      echo "Cloning Jinvexa Web UI repository into ./Jinvexa..."
      git clone https://github.com/ECHELONTECH-ORGANISATION/Jinvexa.git ./Jinvexa
    fi
  fi
fi

case "$ACTION" in
  help|-h|--help)
    usage
    exit 0
    ;;
  status)
    docker compose ps
    exit 0
    ;;
  logs)
    docker compose logs -f --tail 100 "${SERVICES[@]}"
    exit 0
    ;;
  up)
    if [ ${#SERVICES[@]} -gt 0 ]; then
      echo "Starting service(s): ${SERVICES[*]}..."
      docker compose up -d "${SERVICES[@]}"
      wait_healthy "${SERVICES[@]}"
    else
      echo "Starting Jinvexa stack (no rebuild/recreate of unchanged containers)..."
      docker compose up -d
      wait_healthy "${ALL_SERVICES[@]}"
    fi
    ;;
  build)
    if [ ${#SERVICES[@]} -gt 0 ]; then
      echo "Rebuilding & updating ONLY: ${SERVICES[*]}..."
      docker compose up -d --build --no-deps "${SERVICES[@]}"
      wait_healthy "${SERVICES[@]}"
    else
      echo "Rebuilding & updating all services..."
      docker compose up -d --build
      wait_healthy "${ALL_SERVICES[@]}"
    fi
    ;;
  restart)
    if [ ${#SERVICES[@]} -gt 0 ]; then
      echo "Restarting service(s) (no rebuild): ${SERVICES[*]}..."
      docker compose restart "${SERVICES[@]}"
      wait_healthy "${SERVICES[@]}"
    else
      echo "Restarting all services (no rebuild)..."
      docker compose restart
      wait_healthy "${ALL_SERVICES[@]}"
    fi
    ;;
  recreate)
    if [ ${#SERVICES[@]} -gt 0 ]; then
      echo "Force-recreating ONLY: ${SERVICES[*]}..."
      docker compose up -d --force-recreate --no-deps "${SERVICES[@]}"
      wait_healthy "${SERVICES[@]}"
    else
      echo "Force-recreating all services..."
      docker compose up -d --force-recreate
      wait_healthy "${ALL_SERVICES[@]}"
    fi
    ;;
  *)
    if contains_service "$ACTION"; then
      targets=("$ACTION" "${SERVICES[@]}")
      echo "Starting service(s): ${targets[*]}..."
      docker compose up -d "${targets[@]}"
      wait_healthy "${targets[@]}"
    else
      echo "Unknown action: $ACTION"
      usage
      exit 1
    fi
    ;;
esac

echo ""
docker compose ps
if [ "$ACTION" = "up" ] && [ ${#SERVICES[@]} -eq 0 ]; then
  echo ""
  echo "Open Jinvexa Web UI (Single Port): http://localhost:3000"
  echo "Optional CLI: docker compose exec -it app python App/jinvexa/app.py"
fi
