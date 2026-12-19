#!/bin/sh
set -eu

VAULT_ADDR="${VAULT_ADDR:-http://vault:8200}"
ROLE_ID_FILE="${VAULT_ROLE_ID_FILE:-/vault/auth/role_id}"
SECRET_ID_FILE="${VAULT_SECRET_ID_FILE:-/vault/auth/secret_id}"

echo "Waiting for Vault and AppRole credentials..."
i=0
while [ $i -lt 30 ]; do
  if [ -s "$ROLE_ID_FILE" ] && [ -s "$SECRET_ID_FILE" ]; then
    code=$(curl -s -o /dev/null -w "%{http_code}" "$VAULT_ADDR/v1/sys/health" || true)
    if [ "$code" = "200" ] || [ "$code" = "429" ]; then
      break
    fi
  fi
  i=$((i + 1))
  sleep 1
done

ROLE_ID=$(cat "$ROLE_ID_FILE" | tr -d '\r\n')
SECRET_ID=$(cat "$SECRET_ID_FILE" | tr -d '\r\n')

VAULT_TOKEN=$(curl -sf -X POST \
  -H "Content-Type: application/json" \
  -d "{\"role_id\":\"$ROLE_ID\",\"secret_id\":\"$SECRET_ID\"}" \
  "$VAULT_ADDR/v1/auth/approle/login" | jq -r '.auth.client_token')

if [ -z "$VAULT_TOKEN" ] || [ "$VAULT_TOKEN" = "null" ]; then
  echo "ERROR: Failed to authenticate Postgres container to Vault via AppRole."
  exit 1
fi

PG_JSON=$(curl -sf -H "X-Vault-Token: $VAULT_TOKEN" "$VAULT_ADDR/v1/secret/data/jinvexa/postgres")
export POSTGRES_USER=$(echo "$PG_JSON" | jq -r '.data.data.DB_USER // "jinvexa"')
export POSTGRES_PASSWORD=$(echo "$PG_JSON" | jq -r '.data.data.DB_PASSWORD')
export POSTGRES_DB=$(echo "$PG_JSON" | jq -r '.data.data.DB_NAME // "jinvexa"')

if [ -z "$POSTGRES_PASSWORD" ] || [ "$POSTGRES_PASSWORD" = "null" ]; then
  echo "ERROR: DB_PASSWORD missing in Vault secret/jinvexa/postgres."
  exit 1
fi

echo "Postgres credentials loaded from Vault (db=$POSTGRES_DB, user=$POSTGRES_USER)."
exec docker-entrypoint.sh "$@"
