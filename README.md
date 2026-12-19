# Jinvexa — Containerized Multi-Service AI Learning Platform (`PLATFORM-img` `jinvexa` Branch)

Full containerized **Jinvexa** product stack built on the Echelon `PLATFORM-img` container architecture.

> **Visibility:** Private Organization Repository (`ECHELONTECH-ORGANISATION/PLATFORM-img`)  
> **Database:** Local **PostgreSQL 17 (`db` container)** with credentials loaded from Vault (`secret/jinvexa/postgres`)  
> **LLM Providers:** **NVIDIA NIM** (primary) + **GroqCloud** (automatic backup failover), configured via HashiCorp Vault (`secret/jinvexa/llm`) and `Agents/jinvexa/config.yaml`  
> **Web UI:** Single exposed port **`http://localhost:3000`** (`jinvexa` container, source repo [`ECHELONTECH-ORGANISATION/Jinvexa`](https://github.com/ECHELONTECH-ORGANISATION/Jinvexa), cloned locally at `Jinvexa/` and gitignored here)

---

## 1. Container Fleet (`docker-compose.yml`)

| Container | Hostname / Port | Exposure | Folder | Responsibility |
|---|---|---|---|---|
| **`vault`** | `vault:8200` | Internal | `vault/` | HashiCorp Vault 1.17 (KV v2 `secret/`, AppRole auth, `JWT_SECRET`, `CORS_ORIGINS`, LLM & DB secrets). See [vault/VAULT_SETUP.md](vault/VAULT_SETUP.md). |
| **`db`** | `db:5432` | Internal | `Db/` | PostgreSQL 17 relational & JSONB database (`users`, `sessions`, `profiles`, `lessons`, `manifests`, `audio_metadata`, `course_metadata`, `assignments`, `results`, `progress`). Volume: `db_data`. |
| **`FILES`** | `files:8003` | Internal | `Files/` | Runtime file & mentoring SQLite store (`/data/jinvexa/{lessons,audio,manifests,uploads,assignments,mentoring}`). Volume: `files_data`. |
| **`connectors`** | `connectors:8002` | Internal | `Connectors/` | Postgres adapter (`AuthManager`, `MemoryHandler`), extractors (PDF/DOCX/Web/YouTube/Vision OCR), Edge-TTS. |
| **`agents`** | `agents:8001` | Internal | `Agents/` | Unified AI agent server (`Agents/agents.py`), YAML model catalog (`config.yaml`), Markdown instructions (`instructions/*.md`), `MultiProviderLLMClient`. |
| **`app`** | `app:8000` | Internal | `App/` | FastAPI Backend-for-Frontend (`/api/v1/jinvexa/*`, Vault-backed HS256 JWT auth, `.mp3` audio proxy from `FILES`) + optional CLI (`App/jinvexa/app.py`). |
| **`jinvexa`** | `localhost:3000` | **Host `3000:80`** | `Jinvexa/` *(separate repo)* | Nginx + React 19 SPA serving the Web UI and proxying `/api/*` → `http://app:8000` over a single browser port. |

---

## 2. Targeted Container Lifecycle (Zero Unnecessary Recreates)

| Scenario | Windows PowerShell | Linux / macOS | Behavior |
|---|---|---|---|
| **Daily startup** | `.\start.ps1` | `./start.sh` | `docker compose up -d` (no rebuild, leaves running containers untouched) |
| **Start specific service(s)** | `.\start.ps1 up <svc...>` | `./start.sh up <svc...>` | Starts only the named container(s) |
| **Code / dependency change** | `.\start.ps1 build <svc...>` | `./start.sh build <svc...>` | `up -d --build --no-deps <svc...>` (rebuilds **only** that service) |
| **Updated Vault secrets** | `.\start.ps1 restart <svc...>` | `./start.sh restart <svc...>` | `docker compose restart <svc...>` (zero rebuild/recreate) |
| **Changed `docker-compose.yml`** | `.\start.ps1 recreate <svc...>` | `./start.sh recreate <svc...>` | `up -d --force-recreate --no-deps <svc...>` |
| **Status / Logs** | `.\start.ps1 status` / `.\start.ps1 logs <svc>` | `./start.sh status` / `./start.sh logs <svc>` | Shows health/ports or tails one service |
| **Stop one or all** | `.\stop.ps1 [svc...]` | `./stop.sh [svc...]` | `docker compose stop` (preserves containers & volumes for fast resume) |
| **Remove containers** | `.\stop.ps1 down` | `./stop.sh down` | `docker compose down` (preserves persistent data volumes) |

### Common Examples

```powershell
# Update only the Web UI after React changes
.\start.ps1 build jinvexa

# Update only Agents after editing instructions or agent code
.\start.ps1 build agents

# Apply updated NVIDIA / Groq / Postgres Vault secrets without rebuilding
.\start.ps1 restart connectors agents app

# Launch optional interactive CLI
docker compose exec -it app python App/jinvexa/app.py
```

---

## 3. Vault Variables Setup

Zero `.env` files are used inside runtime containers. See [vault/VAULT_SETUP.md](vault/VAULT_SETUP.md) for all secret paths (`secret/jinvexa/llm`, `secret/jinvexa/postgres`, `secret/jinvexa/storage`, `secret/jinvexa/services`) and setup commands.

---

## 4. Repository Branching Strategy

| Branch | Purpose |
|---|---|
| **`main`** | Clean product-free platform template (`vault`, `Db`, `Files`, `Connectors`, `Agents`, `App`) |
| **`Ai-prod`** | Production branch |
| **`Ai-stage`** | Testing / staging branch |
| **`jinvexa`** | Jinvexa product implementation |
