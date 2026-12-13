# Echelon Platform Images (`PLATFORM-img`)

A multi-product, microservice-oriented **container platform architecture** (Appz-Images style) where shared platform containers stay fixed in production and every AI application (such as **Jinvexa**, and upcoming products) plugs in as an isolated product module inside those containers.

> **Visibility:** Private Organization Repository (`ECHELONTECH-ORGANISATION/PLATFORM-img`)

---

## 1. Platform Design & Container Style

Instead of spinning up separate infrastructure stacks per product or scattering plaintext `.env` files across services, the platform uses a **fixed fleet of shared runtime containers** connected over an internal bridge network (`jinvexa-net` / `platform-net`):

1. **Zero `.env` Files in Runtime Containers:** All secrets, database credentials, model hosts, and internal service URLs live inside **HashiCorp Vault** (`vault`). Each container authenticates with its own least-privilege **AppRole** (`role_id` + `secret_id`) mounted read-only at `/vault/auth`.
2. **Product-Namespaced Folders Inside Shared Containers:** Each product lives under `<Container>/<product>/` (e.g., `Agents/jinvexa/`, `Connectors/jinvexa/`, `App/jinvexa/`) and exposes FastAPI routes under `/<product>/...`. Adding a second live product requires **zero new container types**—just adding its product folder and mounting its router.
3. **YAML + Markdown First for AI Agents:** Model catalogs and agent runtime defaults live in `<product>/config.yaml`, and agent prompts/roles live in `<product>/instructions/*.md` loaded automatically by `BaseAgent`.
4. **Centralized File Persistence (`FILES`):** Containers never persist generated artifacts on local container filesystems or repository directories. All runtime-generated files (lessons, audio, manifests, uploads, SQLite databases, exports) are persisted in the **`FILES`** container under `/data/<product>/...` backed by persistent Docker volumes.

---

## 2. Architecture Topology (Existing & Upcoming Containers)

```mermaid
flowchart LR
    User["User / Browser / CLI"] --> WebUI["web:ui (Upcoming)"]
    User --> App["app (:8000)"]
    WebUI --> App
    WebUI --> Agents
    WebUI --> Files

    App --> Agents["agents (:8001)"]
    App --> Connectors["connectors (:8002)"]
    App --> Vault["vault (:8200)"]

    Agents --> Connectors
    Agents --> Vault
    Agents --> Graphs["Graphs (Upcoming)"]
    Agents --> Vectors["Vectors (Upcoming)"]

    Connectors --> Files["FILES (:8003)"]
    Connectors --> Vault
    Connectors --> Graphs
    Connectors --> Vectors
    Connectors --> Ext["External Sources / MongoDB / Ollama / TTS"]

    Graphs --> Vault
    Vectors --> Vault
```

---

## 3. Existing Containers

| Container | Hostname / Port | Folder | Responsibility | Storage & Auth |
|---|---|---|---|---|
| **`vault`** | `vault:8200` | `vault/` | HashiCorp Vault server (auto-init/unseal, KV v2 `secret/`, per-service AppRole policies) | `vault_data`, `vault_keys`, per-service `vault_auth_*` volumes |
| **`FILES`** | `files:8003` | `Files/` | Generic multi-product file & SQLite persistence (`/files/{product}/{category}/...`, `/sqlite/{product}/...`) | `files_data:/data` persistent Docker volume |
| **`connectors`** | `connectors:8002` | `Connectors/` | External data/media connectors & backend persistence (`/<product>/extract`, `/tts`, `/auth/*`, `/sessions/*`, `/profiles/*`, `/assignments/*`, `/mentoring/*`) | Reads MongoDB/Ollama secrets from `vault`; stores generated files in `FILES` |
| **`agents`** | `agents:8001` | `Agents/` | Unified multi-product AI agent server (`Agents/agents.py`), YAML config (`config.yaml`), Markdown instructions (`instructions/*.md`), LLM orchestration | Reads Ollama/model config from `vault`; delegates data/storage to `connectors` |
| **`app`** | `app:8000` | `App/` | Application gateway (`/health`) and product interactive CLI (`App/<product>/app.py`) | AppRole auth to `vault`; talks only to `agents` and `connectors` |

### Product Internal Layout (`jinvexa` example)

- **`Agents/jinvexa/`**
  - `config.yaml` & `config_loader.py` — Model catalog + Vault active model sync
  - `instructions/*.md` — Role & prompt instructions loaded by `BaseAgent`
  - `*Agent.py` — `ConceptExtractionAgent`, `DependencyAgent`, `KnowledgeGapAgent`, `LearningDiscoveryAgent`, `TeachingAgent`, `AssignmentGeneratorAgent`, `AssignmentEvaluatorAgent`, `AssignmentTrackerAgent`, `MentoringAgent`
  - `router.py` — FastAPI router mounted at `/jinvexa/*` by `Agents/agents.py`
- **`Connectors/jinvexa/`**
  - `DataExtractor.py`, `DocumentParser.py`, `ImageToText.py`, `WebsiteParser.py` (Playwright/Chromium), `YouTubeTranscript.py`, `tts.py` (Edge-TTS)
  - `db_config.py`, `AuthManager.py`, `MemoryHandler.py`, `files_client.py`
  - `router.py` — FastAPI router mounted at `/jinvexa/*` by `Connectors/connectors.py`
- **`App/jinvexa/`**
  - `app.py` & `clients.py` — Interactive CLI + HTTP service clients

---

## 4. Upcoming Containers & How Everything Connects

| Upcoming Container | Purpose | Connections & Integration Points |
|---|---|---|
| **`Graphs`** | Knowledge-graph & dependency engine (e.g., Neo4j / Memgraph + graph API) | **Vault:** Fetches graph DB credentials via its own `vault_auth_graphs` AppRole.<br>**Agents:** `DependencyAgent`, `KnowledgeGapAgent`, and `LearningDiscoveryAgent` query/update prerequisite graphs over internal HTTP/Bolt instead of keeping graphs solely inside JSON blobs.<br>**Connectors:** Syncs extracted entities & relationships into `Graphs` during ingestion. |
| **`Vectors`** | Vector database & semantic retrieval service (e.g., Qdrant / Milvus / pgvector) | **Vault:** Fetches API/collection keys & embedding model config from `vault`.<br>**Connectors:** Chunks & embeds ingested documents, transcripts, and lessons (`/<product>/extract`) into product-namespaced vector collections (`<product>_docs`, `<product>_lessons`).<br>**Agents:** `MentoringAgent`, `AssignmentGeneratorAgent`, and `LearningDiscoveryAgent` perform RAG lookups against `Vectors` for grounded context. |
| **`web:ui`** | Unified web frontend (Next.js / React dashboard) | **App / Agents / Connectors / FILES:** Connects over HTTPS/REST/WebSockets to product gateways (`/jinvexa/...`, `/<next_product>/...`) for auth, live discovery chat, course playback (text + streamed `.mp3` audio from `FILES`), interactive assignments, mentoring chat, and graph visualization from `Graphs`. |

### Inter-Container Communication Rules

1. **No Direct Cross-Container Disk Sharing:** Only `FILES` mounts `files_data`, and only `vault` mounts `vault_data` / `vault_keys`.
2. **Least-Privilege Vault Policies:** Each container receives its own AppRole (`vault_auth_<service>`) scoped strictly to the secret paths it needs.
3. **Product Namespace Isolation:**
   - HTTP routes: `/<product>/...` on `agents`, `connectors`, `app`, and `web:ui`
   - Vault secrets: `secret/data/<product>/*`
   - File storage in `FILES`: `/data/<product>/<category>/...`
   - Vector & Graph namespaces: collection/label prefix `<product>_*`

---

## 5. How to Add a New Application / Product

To deploy a second live application alongside `jinvexa` on the **exact same platform containers**:

1. **Provision Vault Secrets & Policies (`vault/entrypoint.sh`)**
   - Add `secret/<product>/...` paths (`mongodb`, `ollama`, `storage`, `services`) and grant read/update permissions in the service AppRole policies.
2. **Add Backend & Connectors (`Connectors/<product>/`)**
   - Implement your connectors, DB/auth handlers, and a `FilesContainerClient(product="<product>")` pointing at `FILES`.
   - Export an `APIRouter(prefix="/<product>")` in `Connectors/<product>/router.py` and register it in `Connectors/connectors.py` (`app.include_router(...)`).
3. **Add AI Agents (`Agents/<product>/`)**
   - Add `<product>/config.yaml` (models & defaults) and `<product>/instructions/*.md` (agent instructions).
   - Implement your agents calling `Connectors/<product>/...` (and `Graphs` / `Vectors` once deployed).
   - Export an `APIRouter(prefix="/<product>")` in `Agents/<product>/router.py` and register it in `Agents/agents.py`.
4. **Add App Interface (`App/<product>/` & `web:ui`)**
   - Add CLI/gateway handlers under `App/<product>/` (and UI views in `web:ui`) targeting `/<product>/*`.
5. **Rebuild & Restart**
   - Run `./start.sh` (Linux/macOS) or `.\start.ps1` (Windows). All existing products remain live on the same container fleet.

---

## 6. Repository Branching Strategy

| Branch | Purpose |
|---|---|
| **`main`** | Platform architecture blueprint, container design standards, and onboarding documentation |
| **`Ai-prod`** | **Production branch** — stable, verified releases for live deployment |
| **`Ai-stage`** | **Testing / Staging branch** — integration testing before promoting to `Ai-prod` |
| **`jinvexa`** | **Jinvexa product branch** — full containerized Jinvexa application (`Agents/`, `App/`, `Connectors/`, `Files/`, `vault/`) |
