# Jinvexa System Performance Optimization Plan (Zero Feature Loss)

**Status:** Master Optimization Blueprint  
**Scope:** Full stack (`Jinvexa` Web UI, `app`, `agents`, `connectors`, `vectors`, `graphs`, `db`, `FILES`, `nginx`, Docker)  
**Golden Rule:** **Zero feature loss, zero API breaking changes, zero UI regressions.** Every optimization must preserve 100% of existing behavior and pass regression verification before merge.

---

## 1. Measured Bottlenecks in the Current Stack

| Layer | Observed Bottleneck | Impact |
|---|---|---|
| **Frontend (`Jinvexa`)** | Single JS bundle: **`926 kB` (`271 kB` gzip)** (`vite build` chunk warning) | Slower initial load, especially on mobile/corporate networks. |
| **Frontend Polling** | `15s` / `5s` TanStack Query polling runs continuously even when tab is inactive | Unnecessary backend traffic and DB reads. |
| **API (`App/jinvexa/router.py`)** | `/courses` and `/catalog` call `get_manifest(s.session_id)` **sequentially inside a loop** (N+1 pattern) | Linear latency growth as course count increases. |
| **Agents (`Agents/jinvexa/`)** | New `httpx.AsyncClient` instantiated per request in remote clients; `900s` blocking generation HTTP call | Extra TCP/TLS handshakes, socket churn, long-lived worker lockup. |
| **Media (`Connectors`)** | `ffmpeg` video rendering pegs CPU (**`177%`**), starving concurrent `edge-tts` calls | Audio timeouts and `audio → text` fallbacks; `137s–280s` per 180s MP4. |
| **Media Streaming** | Large MP4/MP3 streams served through Python instead of range-optimized streaming | Slower seek/scrub in classroom players and higher Python RAM usage. |
| **Database & Vectors (`Db` / `Vectors`)** | No documented pooling cap / N+1 lookups / unindexed filter combinations on high-growth tables (`audit_logs`, `events`, `embeddings`) | Latency rises sharply with org size and 1,000-row imports. |
| **LLM Routing** | Free-tier primary stalls before failing over to backup | Unpredictable tail latency on Ask AI and course generation. |

---

## 2. Frontend Optimizations (`Jinvexa` Web UI)

1. **Route-Level Code Splitting (`React.lazy` + `Suspense`)**
   - Split heavy routes so learners never download admin code (and vice versa):
     - `OrgAdminConsole`, `AdminPage`, `PlatformOrgsPanel`
     - `ClassroomPlayerPage`, `CourseOverviewPage`, `CreatePathPage`
     - `LandingPage`, `MentorHubPage`, `AccomplishmentsPage`
   - Add `rollupOptions.output.manualChunks` to separate `react-vendor`, `query-vendor`, `icons-vendor`, and `markdown-vendor`.
   - **Target:** Initial JS chunk **`< 250 kB` gzip** (zero Vite chunk warnings).
2. **Smart TanStack Query Caching & Polling**
   - Set sane `staleTime` (e.g. `30s–60s` for catalog/profile, `15s` for org summary).
   - Set **`refetchIntervalInBackground: false`** so hidden tabs never spam the API.
   - Cancel active polling queries immediately on sign-out (eliminates transient `401`).
3. **Media & Image Efficiency**
   - Add `loading="lazy"` and `decoding="async"` on all course cover images.
   - Use `poster.png` + `preload="metadata"` on `<video>` in `VideoLessonPlayer.tsx` so opening a lesson doesn't download megabytes upfront.
4. **Render Hygiene**
   - Virtualize large tables (`People`, `Audit Logs`) once rows exceed `100`.
   - Debounce search inputs (`250ms`) so typing never fires an API call per keystroke.
   - Memoize expensive derived maps/filters (`useMemo`) in `OrgAdminConsole` and `MyLearningPage`.

---

## 3. API & Backend Optimizations (`App` & `Connectors`)

1. **Eliminate N+1 Queries in `/courses` & `/catalog`**
   - Replace per-session `get_manifest(s.session_id)` loop with either:
     - **Batched DB/FILES endpoint** (`POST /manifests/batch`), OR
     - **Concurrent `asyncio.gather()`** with bounded semaphore (`limit=8`) + short in-memory TTL cache (`10s`).
   - **Target:** `/courses` and `/catalog` p95 latency **`< 150ms`** even with `50–200` courses.
2. **Reuse HTTP Connections (`httpx.AsyncClient` Singleton)**
   - Share a single pooled `httpx.AsyncClient` (with keep-alive limits & explicit timeouts) inside `App/jinvexa/clients.py` and `Agents/jinvexa/remote_clients.py` instead of opening/closing a client per request.
3. **HTTP Range Requests (`206 Partial Content`) & Streaming**
   - Serve MP4/MP3/VTT directly with proper `Accept-Ranges: bytes`, `ETag`, and `Cache-Control: private, max-age=3600` (or via Nginx `X-Accel-Redirect` from `FILES` volume for near-zero Python RAM overhead).
4. **Response Compression & Lean Payloads**
   - Enable Gzip/Brotli compression in Nginx for JSON, JS, CSS, SVG, and VTT responses.
   - Paginate heavy endpoints (`audit_logs`, `people`, `reports`) with cursor or limit/offset pagination instead of returning unbounded lists.
5. **Fast Non-Blocking Document Uploads**
   - Stream uploads to disk/`FILES` in chunks rather than reading entire PDFs/DOCXs into Python RAM.

---

## 4. Agents, AI & Generation Pipeline Optimizations (`Agents`)

1. **Decouple Long Generation into Async Worker (Zero `900s` Hold)**
   - Move `POST /courses/{id}/generate` onto Redis/ARQ job queue returning `202 Accepted`.
   - Run **non-video lessons** (`text` & `audio`) concurrently (`concurrency=4`), while routing `video` renders to the isolated `media-worker` (`concurrency=1–2`).
2. **LLM Latency & Cost Optimization**
   - **Lower primary failover timeout** for interactive calls (e.g., `Ask AI`, discovery chat) so users don't wait `30s+` on a stalled provider before switching to backup.
   - **Response caching** keyed by normalized prompt + model + `org_id` for repeatable tasks (concept extraction, static Q&A, summary cards).
   - **Compact prompts:** trim unnecessary markdown/history noise before sending to LLMs (faster TTFT + lower token usage).
   - Keep **single-TTS** generation for video lessons (do not synthesize narration twice).
3. **Thread / Loop Hygiene**
   - Ensure CPU-bound or blocking `requests`/`psycopg2` calls never run directly on the FastAPI event loop (always `run_in_executor` / async client).

---

## 5. Media Rendering Optimizations (`Connectors` / `media-worker`)

1. **Isolate Video Rendering CPU**
   - Move `ffmpeg` video jobs into a dedicated `media-worker` container with explicit `cpus` and `mem_limit` caps so `connectors` and `edge-tts` stay snappy at `< 15%` CPU.
2. **Content-Hash Scene Caching**
   - Cache rendered scene clips & mastered scene MP3s by `sha256(scene_json + voice + theme_version)`.
   - Re-generating or editing 1 scene re-renders **only that scene** instead of all 6.
3. **Faster FFmpeg Pipeline**
   - Keep `last_rgb_bytes` keyframe caching for calm hold frames.
   - Pass explicit `-threads 2` (prevents thread thrashing inside containers) and `-preset veryfast -crf 22 -movflags +faststart`.
   - Avoid double PNG disk round-trips by piping straight to `ffmpeg` stdin or using `/dev/shm` tmpfs for scratch frames.
4. **Font & Shadow Caching**
   - Keep `_FONT_CACHE`, `_SHADOW_CACHE`, and reusable `base_canvas` pre-built once per worker process (not once per video!).

---

## 6. Database & Vector Search Optimizations (`Db` & `Vectors`)

1. **Connection Pooling**
   - Use bounded connection pooling (`psycopg2.pool.ThreadedConnectionPool` or PgBouncer) across `App`, `Connectors`, and `Vectors` instead of opening fresh Postgres connections per request.
2. **Targeted Indexes (Zero Schema Breakage — Additive Only)**
   - Composite indexes for hot multi-tenant queries:
     - `org_members(org_id, status, role)`
     - `org_enrollments(org_id, user_id, status)`
     - `org_audit_logs(org_id, created_at DESC)`
     - `learning_events(org_id, user_id, event_type, created_at DESC)`
     - `sessions(user_id, last_accessed DESC)`
3. **Vector Search (`pgvector`) Tuning**
   - Create **HNSW** index (`vector_cosine_ops`) on embedding column for fast top-k retrieval as doc libraries grow.
   - Always filter by `org_id` namespace **first** so queries only scan the tenant's slice (faster + safer).
4. **Bulk CSV Import Batching**
   - Use `execute_values` / `COPY` batches of `250` rows instead of single-row `INSERT`s so `1,000`-row CSV imports finish in **`< 2s`** without timeouts.

---

## 7. Nginx & Docker Infrastructure Optimizations

1. **Nginx (`Jinvexa/nginx.conf`)**
   - Enable `gzip on;` (`gzip_comp_level 5`, types: `text/plain text/css application/json application/javascript text/xml image/svg+xml text/vtt`).
   - Add `Cache-Control: public, max-age=31536000, immutable` for `/assets/*` hashed build outputs; `no-cache` for `index.html`.
   - Enable `keepalive` upstream pooling to `app`.
2. **Docker Build & Runtime**
   - Keep `.dockerignore` clean (exclude `node_modules`, `__pycache__`, `.git`, logs, temp media).
   - Keep multi-stage builds for `jinvexa` UI (`node` builder → tiny `nginx:alpine` runtime).
   - Add explicit `deploy.resources.limits` (`cpus` & `memory`) for every container so one heavy render never starves `db`, `app`, or `jinvexa`.
   - Periodically prune temp scratch files in `/tmp/jinvexa_*` via TTL cleanup so container disk never fills up.

---

## 8. Zero-Feature-Loss Verification Matrix

Every optimization PR must pass these **exact parity checks** before merging:

| Area | Verification Check | Target / Gate |
|---|---|---|
| **UI Build & Features** | `tsc -b && vite build` + route click-through | `0` errors; initial chunk `< 250 kB` gzip; all routes/auth/tabs identical |
| **API Contracts** | Full Org Layer E2E suite + personal-user regression | **100% pass** (`82/82` assertions), zero schema/field removals |
| **Tenant Isolation** | Cross-org query & vector namespace check (`SEC-002`) | `0` cross-tenant leaks |
| **Media Quality** | `Connectors/tests/test_video_generator.py` | **PASS** (`h264`, `aac`, `mov_text`, `WEBVTT`, `>= 180s`, crisp white theme) |
| **CPU Contention** | Concurrent `video` + `audio` course generation | `0` TTS timeouts; planned `audio` lessons stay `audio` |
| **CSV Scale** | Import `1,000`-row `large_people.csv` | Completes cleanly with accurate row report in `< 5s` |
| **Rollback Safety** | All DB indexes/changes strictly additive; feature flags unchanged | Instant revert with zero data loss |

---

## 9. Recommended Implementation Order (Highest ROI First)

1. **Quick Wins (1 day):** Route-level `React.lazy` splitting + Nginx gzip/cache headers + `refetchIntervalInBackground: false` + shared `httpx.AsyncClient` pooling.
2. **Latency Wins (1–2 days):** Eliminate N+1 `get_manifest` loop + additive Postgres indexes + batched `250`-row CSV imports + lower interactive LLM failover timeout.
3. **Heavy Compute Wins (2–3 days):** Isolated `media-worker` + Redis/ARQ async generation queue + content-hash scene caching + `X-Accel-Redirect` / range media streaming.
4. **Scale Validation (0.5 day):** Benchmark before/after numbers (bundle size, `/courses` p95, `1,000`-row import, concurrent video+audio generation) and log results in release notes.
