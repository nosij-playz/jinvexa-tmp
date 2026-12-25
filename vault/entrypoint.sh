#!/bin/sh
set -eu

export VAULT_ADDR="http://127.0.0.1:8200"
KEYS_DIR="/vault/keys"
AUTH_OUT_DIR="/vault/auth-out"
mkdir -p "$KEYS_DIR" "$AUTH_OUT_DIR" /vault/file

vault server -config=/vault/config/vault.hcl &
VAULT_PID=$!

cleanup() {
  kill -TERM "$VAULT_PID" 2>/dev/null || true
  wait "$VAULT_PID" 2>/dev/null || true
}
trap cleanup INT TERM

echo "Waiting for Vault HTTP listener..."
i=0
while [ $i -lt 30 ]; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "$VAULT_ADDR/v1/sys/health" || true)
  if [ "$code" != "000" ]; then
    break
  fi
  i=$((i + 1))
  sleep 1
done

INIT_STATUS=$(curl -s "$VAULT_ADDR/v1/sys/init" | jq -r '.initialized')
if [ "$INIT_STATUS" != "true" ]; then
  echo "Initializing Vault..."
  vault operator init -key-shares=1 -key-threshold=1 -format=json > "$KEYS_DIR/init.json"
  jq -r '.unseal_keys_b64[0]' "$KEYS_DIR/init.json" > "$KEYS_DIR/unseal.key"
  jq -r '.root_token' "$KEYS_DIR/init.json" > "$KEYS_DIR/root.token"
  chmod 600 "$KEYS_DIR/init.json" "$KEYS_DIR/unseal.key" "$KEYS_DIR/root.token"
fi

SEALED=$(curl -s "$VAULT_ADDR/v1/sys/seal-status" | jq -r '.sealed')
if [ "$SEALED" = "true" ]; then
  echo "Unsealing Vault..."
  vault operator unseal "$(cat "$KEYS_DIR/unseal.key")" >/dev/null
fi

export VAULT_TOKEN="$(cat "$KEYS_DIR/root.token")"

# Enable KV v2 at secret/ if not present
if ! vault secrets list -format=json | jq -e '."secret/"' >/dev/null 2>&1; then
  echo "Enabling KV v2 secrets engine at secret/..."
  vault secrets enable -path=secret kv-v2
fi

# Enable AppRole auth if not present
if ! vault auth list -format=json | jq -e '."approle/"' >/dev/null 2>&1; then
  echo "Enabling AppRole auth method..."
  vault auth enable approle
fi

# Policies
vault policy write jinvexa-db - <<'EOF'
path "secret/data/jinvexa/postgres" {
  capabilities = ["read"]
}
EOF

vault policy write jinvexa-files - <<'EOF'
path "secret/data/jinvexa/postgres" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/storage" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/services" {
  capabilities = ["read"]
}
EOF

vault policy write jinvexa-connectors - <<'EOF'
path "secret/data/jinvexa/postgres" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/storage" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/llm" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/services" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/youtube" {
  capabilities = ["read", "create", "update"]
}
EOF

vault policy write jinvexa-agents - <<'EOF'
path "secret/data/jinvexa/llm" {
  capabilities = ["read", "create", "update"]
}
path "secret/data/jinvexa/storage" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/services" {
  capabilities = ["read"]
}
EOF

vault policy write jinvexa-app - <<'EOF'
path "secret/data/jinvexa/llm" {
  capabilities = ["read", "create", "update"]
}
path "secret/data/jinvexa/storage" {
  capabilities = ["read"]
}
path "secret/data/jinvexa/services" {
  capabilities = ["read"]
}
EOF

provision_approle() {
  svc="$1"
  policy="$2"
  mkdir -p "$AUTH_OUT_DIR/$svc"
  vault write "auth/approle/role/$svc" \
    token_policies="$policy" \
    token_ttl="24h" \
    token_max_ttl="72h" \
    secret_id_num_uses=0 >/dev/null
  vault read -field=role_id "auth/approle/role/$svc/role-id" > "$AUTH_OUT_DIR/$svc/role_id"
  vault write -f -field=secret_id "auth/approle/role/$svc/secret-id" > "$AUTH_OUT_DIR/$svc/secret_id"
  chmod 644 "$AUTH_OUT_DIR/$svc/role_id" "$AUTH_OUT_DIR/$svc/secret_id"
}

provision_approle "db" "jinvexa-db"
provision_approle "files" "jinvexa-files"
provision_approle "connectors" "jinvexa-connectors"
provision_approle "agents" "jinvexa-agents"
provision_approle "app" "jinvexa-app"

# Seed default configuration entries if missing (never overwrites existing secrets)
if ! vault kv get secret/jinvexa/llm >/dev/null 2>&1; then
  vault kv put secret/jinvexa/llm \
    PRIMARY_PROVIDER="nvidia" \
    NVIDIA_BASE_URL="https://integrate.api.nvidia.com/v1" \
    NVIDIA_API_KEY="" \
    BACKUP_PROVIDER="groq" \
    GROQ_BASE_URL="https://api.groq.com/openai/v1" \
    GROQ_API_KEY="" \
    MODEL="nvidia/nemotron-3.5-lightning-30b-a3b" \
    BACKUP_MODEL="openai/gpt-oss-20b" \
    VISION_MODEL="nvidia/nemotron-3.5-super-vl-120b-a12b" >/dev/null
fi

if ! vault kv get secret/jinvexa/storage >/dev/null 2>&1; then
  vault kv put secret/jinvexa/storage \
    STORAGE_DIR="/data/memory_storage" \
    STORAGE_TYPE="postgres" \
    LEARN_FILES_DIR="/data/learn_files" \
    PROFILES_DIR="/data/profiles" >/dev/null
else
  CUR_STORAGE="$(vault kv get -field=STORAGE_TYPE secret/jinvexa/storage 2>/dev/null || true)"
  if [ "$CUR_STORAGE" = "mongodb" ] || [ -z "$CUR_STORAGE" ]; then
    vault kv patch secret/jinvexa/storage STORAGE_TYPE="postgres" >/dev/null
  fi
fi

if ! vault kv get secret/jinvexa/services >/dev/null 2>&1; then
  vault kv put secret/jinvexa/services \
    FILES_SERVICE_URL="http://files:8003" \
    CONNECTORS_SERVICE_URL="http://connectors:8002" \
    AGENTS_SERVICE_URL="http://agents:8001" \
    APP_SERVICE_URL="http://app:8000" \
    CORS_ORIGINS="http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173" \
    JWT_SECRET="$(cat /proc/sys/kernel/random/uuid)-$(cat /proc/sys/kernel/random/uuid)" >/dev/null
elif ! vault kv get -field=JWT_SECRET secret/jinvexa/services >/dev/null 2>&1; then
  vault kv patch secret/jinvexa/services \
    CORS_ORIGINS="http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173" \
    JWT_SECRET="$(cat /proc/sys/kernel/random/uuid)-$(cat /proc/sys/kernel/random/uuid)" >/dev/null
fi

if ! vault kv get secret/jinvexa/postgres >/dev/null 2>&1; then
  vault kv put secret/jinvexa/postgres \
    DB_HOST="db" \
    DB_PORT="5432" \
    DB_NAME="jinvexa" \
    DB_USER="jinvexa" \
    DB_PASSWORD="$(cat /proc/sys/kernel/random/uuid | tr -d '-')" >/dev/null
fi

echo "Vault is unsealed, AppRoles provisioned, and secrets ready."
wait "$VAULT_PID"
