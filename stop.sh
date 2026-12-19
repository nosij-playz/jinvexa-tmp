#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ "${1:-}" = "help" ] || [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  cat <<'EOF'
Jinvexa Stop Helper

Usage:
  ./stop.sh              Stop all running containers (keeps containers & volumes for fast resume)
  ./stop.sh <svc...>     Stop ONLY the specified container(s) (e.g. ./stop.sh jinvexa)
  ./stop.sh down         Remove containers & network (preserves all persistent data volumes)
EOF
  exit 0
fi

if [ "${1:-}" = "down" ]; then
  echo "Removing containers & network (data volumes preserved)..."
  docker compose down
  echo "Stack brought down cleanly."
  exit 0
fi

if [ $# -gt 0 ]; then
  echo "Stopping service(s): $*..."
  docker compose stop "$@"
  echo "Stopped: $*"
else
  echo "Stopping all Jinvexa containers (preserving containers & volumes)..."
  docker compose stop
  echo "All Jinvexa containers stopped."
fi
