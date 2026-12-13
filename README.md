# Jinvexa — Containerized Multi-Service AI Learning Platform (`PLATFORM-img` `jinvexa` Branch)

Full containerized **Jinvexa** product stack built on the Echelon `PLATFORM-img` container architecture.

> **Visibility:** Private Organization Repository (`ECHELONTECH-ORGANISATION/PLATFORM-img`)  
> **LLM Providers:** **NVIDIA NIM** (primary free OpenAI-compatible endpoint) + **GroqCloud** (automatic backup failover), configured via HashiCorp Vault (`secret/jinvexa/llm`) and `Agents/jinvexa/config.yaml`.

---

## 1. Container Fleet (`docker-compose.yml`)

| Container | Hostname / Port | Folder | Responsibility | Storage & Auth |
|---|---|---|---|---|
| **`vault`** | `vault:8200` | `vault/` | HashiCorp Vault server (auto-init/unseal, KV v2 `secret/`, per-service AppRole policies) | `vault_data`, `vault_keys`, `vault_auth_*` volumes |
| **`FILES`** | `files:8003` | `Files/` | Generic multi-product file & SQLite persistence (`/files/jinvexa/{category}/...`, `/sqlite/jinvexa/...`) | `files_data:/data` persistent Docker volume |
| **`connectors`** | `connectors:8002` | `Connectors/` | External data/media connectors, Vision/OCR fallback, TTS, auth & MongoDB persistence (`/jinvexa/*`) | Reads `jinvexa/mongodb`, `jinvexa/llm`, `jinvexa/storage` from `vault`; persists files in `FILES` |
| **`agents`** | `agents:8001` | `Agents/` | Unified multi-product AI agent server (`Agents/agents.py`), YAML model catalog (`Agents/jinvexa/config.yaml`), Markdown instructions (`Agents/jinvexa/instructions/*.md`), `MultiProviderLLMClient` | Reads `jinvexa/llm` from `vault`; delegates data/storage to `connectors` |
| **`app`** | `app:8000` | `App/` | Application gateway (`/health`) and interactive CLI (`App/jinvexa/app.py`) | AppRole auth to `vault`; talks only to `agents` and `connectors` |

> **Web UI:** Maintained completely outside this repository in a separate web UI repository, integrating over HTTP/REST with `app` / `agents` / `connectors` / `FILES`.

---

## 2. LLM Provider & Vault Configuration

- **Zero `.env` files** inside runtime containers (`FILES`, `connectors`, `agents`, `app`).
- **Primary Provider:** NVIDIA NIM (`https://integrate.api.nvidia.com/v1`), default chat model `nvidia/nemotron-3.5-lightning-30b-a3b`, default vision model `nvidia/nemotron-3.5-super-vl-120b-a12b`.
- **Backup Provider (Automatic Failover):** GroqCloud (`https://api.groq.com/openai/v1`), default backup model `openai/gpt-oss-20b`.
- **Vault Secret Path:** `secret/jinvexa/llm`
  - `PRIMARY_PROVIDER`, `NVIDIA_BASE_URL`, `NVIDIA_API_KEY`
  - `BACKUP_PROVIDER`, `GROQ_BASE_URL`, `GROQ_API_KEY`
  - `MODEL`, `BACKUP_MODEL`, `VISION_MODEL`

---

## 3. Quick Start

```bash
# Linux / macOS
./start.sh
./stop.sh
```

```powershell
# Windows
.\start.ps1
.\stop.ps1
```

Interactive CLI:

```bash
docker compose exec -it app python App/jinvexa/app.py
```

---

## 4. Repository Branching Strategy

| Branch | Purpose |
|---|---|
| **`main`** | Clean platform template (no product folders) — clone to build a new application |
| **`Ai-prod`** | Production branch |
| **`Ai-stage`** | Testing / staging branch |
| **`jinvexa`** | Jinvexa product implementation (`Agents/`, `App/`, `Connectors/`, `Files/`, `vault/`) |
