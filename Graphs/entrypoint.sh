#!/usr/bin/env bash
set -euo pipefail

mkdir -p /opt/airflow/data /opt/airflow/logs

AIRFLOW_ADMIN_USER="${AIRFLOW_ADMIN_USER:-airflow}"
AIRFLOW_ADMIN_PASS="${AIRFLOW_ADMIN_PASS:-jinvexa-graphs-internal}"

echo "[Graphs] Initializing Airflow metadata DB..."
airflow db migrate

echo "[Graphs] Ensuring Airflow API user exists..."
airflow users create \
    --username "${AIRFLOW_ADMIN_USER}" \
    --firstname Platform \
    --lastname Admin \
    --role Admin \
    --email admin@jinvexa.local \
    --password "${AIRFLOW_ADMIN_PASS}" || true

echo "[Graphs] Starting Airflow scheduler..."
airflow scheduler &
SCHED_PID=$!

echo "[Graphs] Starting Airflow webserver on :8080..."
exec airflow webserver --port 8080
