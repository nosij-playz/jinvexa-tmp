#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -f "./Jinvexa/Dockerfile" ]; then
  echo "Cloning Jinvexa Web UI repository into ./Jinvexa..."
  git clone https://github.com/ECHELONTECH-ORGANISATION/Jinvexa.git ./Jinvexa
fi

echo "Starting Jinvexa containers (vault, db, files, connectors, agents, app, jinvexa)..."
docker compose up -d --build

echo ""
echo "Waiting for all containers to become healthy..."
for svc in vault db files connectors agents app jinvexa; do
  cid=$(docker compose ps -q "$svc")
  if [ -z "$cid" ]; then
    echo "ERROR: Container for service '$svc' did not start."
    exit 1
  fi
  for i in $(seq 1 40); do
    status=$(docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null || echo "starting")
    if [ "$status" = "healthy" ]; then
      echo "  [OK] $svc is healthy"
      break
    fi
    if [ "$i" -eq 40 ]; then
      echo "  [WARN] $svc status is '$status'"
    fi
    sleep 2
  done
done

echo ""
docker compose ps
echo ""
echo "Open Jinvexa Web UI (Single Port):"
echo "  http://localhost:3000"
echo ""
echo "To launch the optional interactive CLI:"
echo "  docker compose exec -it app python App/jinvexa/app.py"
