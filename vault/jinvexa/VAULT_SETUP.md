# HashiCorp Vault Variables Setup Guide (`vault/`)

Jinvexa uses **HashiCorp Vault 1.17** (`vault` container) for **100% of secrets and runtime configuration**. Runtime containers (`FILES`, `connectors`, `agents`, `app`, `jinvexa`) **never use `.env` files**—every API key, database credential, service URL, CORS allowlist, and JWT signing key is stored in Vault KV v2 (`secret/jinvexa/*`) and accessed via least-privilege AppRoles mounted read-only at `/vault/auth`.

---

## 1. Complete Vault Secret Paths & Variables

### A. LLM Providers & Models — `secret/jinvexa/llm`

| Variable | Default / Example | Description |
|---|---|---|
| `PRIMARY_PROVIDER` | `nvidia` | Primary LLM provider (`nvidia` or `groq`) |
| `NVIDIA_BASE_URL` | `https://integrate.api.nvidia.com/v1` | NVIDIA NIM OpenAI-compatible base URL |
| `NVIDIA_API_KEY` | `nvapi-...` **(Required)** | Personal free NVIDIA NIM API key |
| `BACKUP_PROVIDER` | `groq` | Automatic failover LLM provider |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | GroqCloud OpenAI-compatible base URL |
| `GROQ_API_KEY` | `gsk_...` **(Required for failover)** | Personal free GroqCloud API key |
| `MODEL` | `nvidia/nemotron-3.5-lightning-30b-a3b` | Active chat model (`nvidia/*` or `groq` model ID) |
| `BACKUP_MODEL` | `openai/gpt-oss-20b` | Backup chat model used on primary error / HTTP 429 |
| `VISION_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Vision / OCR model used for image extraction |

### B. PostgreSQL (`db` Container) — `secret/jinvexa/postgres`

| Variable | Default / Auto-Seeded | Description |
|---|---|---|
| `DB_HOST` | `db` | Internal DNS hostname for the Postgres `db` container |
| `DB_PORT` | `5432` | PostgreSQL port inside `jinvexa-net` |
| `DB_NAME` | `jinvexa` | PostgreSQL database name |
| `DB_USER` | `jinvexa` | PostgreSQL user |
| `DB_PASSWORD` | Auto-generated UUID on first boot | PostgreSQL password loaded by both `db` and `connectors` from Vault |

### C. Storage Settings — `secret/jinvexa/storage`

| Variable | Default | Description |
|---|---|---|
| `STORAGE_TYPE` | `postgres` | Primary DB store (`postgres` or `json` fallback in `FILES`) |
| `STORAGE_DIR` | `/data/memory_storage` | Storage subpath inside `FILES` container |
| `LEARN_FILES_DIR` | `/data/learn_files` | Learning artifact subpath inside `FILES` container |
| `PROFILES_DIR` | `/data/profiles` | Profile subpath inside `FILES` container |

### D. Internal Services, CORS & JWT — `secret/jinvexa/services`

| Variable | Default / Auto-Seeded | Description |
|---|---|---|
| `FILES_SERVICE_URL` | `http://files:8003` | Internal DNS URL for `FILES` container |
| `CONNECTORS_SERVICE_URL` | `http://connectors:8002` | Internal DNS URL for `connectors` container |
| `AGENTS_SERVICE_URL` | `http://agents:8001` | Internal DNS URL for `agents` container |
| `APP_SERVICE_URL` | `http://app:8000` | Internal DNS URL for `app` FastAPI BFF container |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed browser origins |
| `JWT_SECRET` | Auto-generated UUID pair on first boot | HMAC-SHA256 signing secret used by `App` FastAPI BFF |

---

## 2. How to Set or Update Vault Variables

> Ensure containers are running first (`.\start.ps1` on Windows or `./start.sh` on Linux/macOS).

### Method 1 — Python Helper Script (`vault/seed_from_env.py`)

Run from `D:\Jinvexa` after starting containers:

**Set NVIDIA NIM & GroqCloud API keys directly:**
```powershell
python vault/seed_from_env.py --nvidia-key "nvapi-YOUR_KEY" --groq-key "gsk_YOUR_KEY"
```

**Or import from a temporary local `.env` file (delete `.env` afterward — it is never read at runtime):**
```env
NVIDIA_API_KEY=nvapi-YOUR_KEY
GROQ_API_KEY=gsk_YOUR_KEY
DB_HOST=db
DB_PORT=5432
DB_NAME=jinvexa
DB_USER=jinvexa
DB_PASSWORD=your_postgres_password
```
```powershell
python vault/seed_from_env.py --env-file .env
```

---

### Method 2 — Direct Vault CLI inside the `vault` Container

This works even when Vault port `8200` is internal-only on `jinvexa-net`.

**Linux / macOS (`bash`):**
```bash
# Update LLM API keys (patch preserves existing model fields)
docker exec vault sh -c '
  VAULT_ADDR=http://127.0.0.1:8200 \
  VAULT_TOKEN=$(cat /vault/keys/root.token) \
  vault kv patch secret/jinvexa/llm \
    NVIDIA_API_KEY="nvapi-YOUR_KEY" \
    GROQ_API_KEY="gsk_YOUR_KEY"
'

# Update Postgres credentials (restart db/connectors afterward)
docker exec vault sh -c '
  VAULT_ADDR=http://127.0.0.1:8200 \
  VAULT_TOKEN=$(cat /vault/keys/root.token) \
  vault kv put secret/jinvexa/postgres \
    DB_HOST="db" \
    DB_PORT="5432" \
    DB_NAME="jinvexa" \
    DB_USER="jinvexa" \
    DB_PASSWORD="your_postgres_password"
'
```

**Windows (`PowerShell`):**
```powershell
docker exec vault sh -c 'VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=$(cat /vault/keys/root.token) vault kv patch secret/jinvexa/llm NVIDIA_API_KEY="nvapi-YOUR_KEY" GROQ_API_KEY="gsk_YOUR_KEY"'

docker exec vault sh -c 'VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=$(cat /vault/keys/root.token) vault kv put secret/jinvexa/postgres DB_HOST="db" DB_PORT="5432" DB_NAME="jinvexa" DB_USER="jinvexa" DB_PASSWORD="your_postgres_password"'
```

---

## 3. Verifying & Refreshing Secrets

### Read Back Stored Secrets (Admin Verification)
```bash
docker exec vault sh -c 'VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=$(cat /vault/keys/root.token) vault kv get secret/jinvexa/llm'
docker exec vault sh -c 'VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=$(cat /vault/keys/root.token) vault kv get secret/jinvexa/postgres'
docker exec vault sh -c 'VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=$(cat /vault/keys/root.token) vault kv get secret/jinvexa/services'
```

### Apply Updated Credentials Immediately
Runtime services cache Vault reads briefly (up to `30s`) and initialize DB/clients at startup. After updating Postgres or API keys, restart **only** the affected containers (no rebuild or recreate needed):
```powershell
.\start.ps1 restart connectors agents app
```
```bash
./start.sh restart connectors agents app
```

### Verify via Web UI / BFF Endpoint (Zero Secrets Exposed)
Once running on port `3000`:
```bash
curl -s http://localhost:3000/api/health
```

---

## 4. AppRole Least-Privilege Access Map

Each container authenticates automatically using its own read-only `/vault/auth` volume provisioned by [entrypoint.sh](file:///D:/Jinvexa/vault/entrypoint.sh):

| Container | Vault Policy | Permitted Secret Paths |
|---|---|---|
| `db` | `jinvexa-db` | Read `postgres` |
| `FILES` | `jinvexa-files` | Read `postgres`, `storage`, `services` |
| `connectors` | `jinvexa-connectors` | Read `postgres`, `storage`, `llm`, `services` |
| `agents` | `jinvexa-agents` | Read/Create/Update `llm`; Read `storage`, `services` |
| `app` | `jinvexa-app` | Read/Create/Update `llm`; Read `storage`, `services` |
| `jinvexa` (UI) | *None* | Pure Nginx + React SPA; **zero Vault access and zero secrets** |
