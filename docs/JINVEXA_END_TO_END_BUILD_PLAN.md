# Jinvexa — Full End-to-End Build Plan, Business Rules & Scenarios

> **Product:** Jinvexa AI Learning Platform (Coursera-Style Web Experience)  
> **UI Repository:** [`ECHELONTECH-ORGANISATION/Jinvexa`](https://github.com/ECHELONTECH-ORGANISATION/Jinvexa) (`PRIVATE`, local path `D:\Jinvexa\Jinvexa/`)  
> **Platform Repository:** [`ECHELONTECH-ORGANISATION/PLATFORM-img`](https://github.com/ECHELONTECH-ORGANISATION/PLATFORM-img) (`PRIVATE`, branches `main`, `jinvexa`, `jinvexa-vinayc`, `Ai-stage`, `Ai-prod`)  
> **Status:** **Phase 0 & Phase 1 Complete** · **Phases 2–6 Ready to Execute**

---

## 1. Scope & Architectural Boundaries

### 1.1 In Scope
- **Single-port Coursera-style React Web UI** (`jinvexa` container on `http://localhost:3000`, Nginx serving Vite/React SPA + reverse-proxying `/api/*` → `http://app:8000`).
- **FastAPI Backend-for-Frontend (`app` container)** exposing all web APIs under `/api/v1/jinvexa/*` with Vault-backed HS256 JWT authentication and `.mp3`/lesson proxying.
- **9 AI Agents (`agents` container)** configured via YAML (`config.yaml`) and Markdown instructions (`instructions/*.md`), powered by **NVIDIA NIM** (primary) + **GroqCloud** (automatic backup failover).
- **Connectors & Ingestion (`connectors` container)** supporting PDF, DOCX, TXT, Image Vision OCR, Websites (Playwright/Chromium), YouTube transcripts, and Edge-TTS narration.
- **PostgreSQL 17 (`db` container)** storing all relational & JSONB application records (`users`, `sessions`, `profiles`, `lessons`, `manifests`, `audio_metadata`, `course_metadata`, `assignments`, `results`, `progress`).
- **Centralized File Store (`FILES` container)** persisting generated `.txt`/`.md` lessons, `.mp3` audio, manifests, uploads, assignment JSON backups, and AI Mentor SQLite DB (`mentoring_memory.db`).
- **HashiCorp Vault (`vault` container)** holding 100% of secrets, DB credentials, LLM API keys, `JWT_SECRET`, and `CORS_ORIGINS` via least-privilege AppRoles.
- **Targeted Container Lifecycle Scripts** (`start.ps1`, `start.sh`, `stop.ps1`, `stop.sh`) supporting per-service `up`, `build`, `restart`, `recreate`, `stop`, `status`, and `logs`.

### 1.2 Out of Scope (Future Platform Phases)
- Dedicated `Graphs` (Neo4j/Memgraph) and `Vectors` (Qdrant/pgvector) containers (planned at `PLATFORM-img` level).
- External payment/billing, SSO/OAuth2 social login, and multi-org tenant admin console.
- Migrating `mentoring_memory.db` SQLite history from `FILES` into Postgres (optional follow-up).

### 1.3 System Architecture

```mermaid
flowchart LR
    User["Learner Browser\n(Only Port :3000)"] --> UI["jinvexa Container\nNginx + React 19 SPA"]

    subgraph Net["Docker Internal Network (jinvexa-net)"]
        UI -->|"/api/* proxy"| App["app (:8000)\nFastAPI BFF + JWT"]
        App -->|"/jinvexa/*"| Agents["agents (:8001)\n9 AI Agents"]
        App -->|"/jinvexa/*"| Conn["connectors (:8002)\nPostgres + OCR + TTS"]
        App -->|"/files/jinvexa/*"| Files["FILES (:8003)\nLessons, Audio, Uploads, SQLite"]
        Conn --> Db["db (:5432)\nPostgreSQL 17"]
        Conn --> Files
        Agents --> Conn
        App --> Vault["vault (:8200)\nKV v2 + AppRole"]
        Agents --> Vault
        Conn --> Vault
        Db --> Vault
    end

    Agents --> LLM["NVIDIA NIM (Primary)\nGroqCloud (Backup)"]
    Conn --> LLM
```

---

## 2. User Personas & Core Goals

| Persona | Primary Goals | Key Surfaces |
|---|---|---|
| **Learner** | Discover a tailored roadmap, read & listen to structured lessons, ask AI Mentor questions, take graded assessments, earn certificates | `/`, `/explore/new`, `/learn/:sessionId`, `/learn/:sessionId/lesson/:idx`, `/learn/:sessionId/assignment/:aid`, `/mentor`, `/accomplishments` |
| **Power Learner / Creator** | Upload PDFs/DOCX/images or paste web/YouTube sources, inspect prerequisite graphs, switch active LLM model | `/explore/new`, `/learn/:sessionId`, `/settings` |
| **Platform Operator** | Manage Vault secrets, rebuild only changed containers, inspect health & logs, promote branches safely | `start.ps1`/`start.sh`, `stop.ps1`/`stop.sh`, `vault/VAULT_SETUP.md`, `/api/health` |

---

## 3. Business Rules Matrix (`BR-01` – `BR-25`)

### 3.1 Authentication, Authorization & Tenant Isolation
- **`BR-01` (Single Auth Boundary):** Every `/api/v1/jinvexa/*` endpoint except `/auth/login` and `/auth/register` **must** require a valid HS256 JWT token (`Authorization: Bearer <token>` or `?token=<token>` for HTML5 `<audio>` streaming).
- **`BR-02` (Per-User Ownership):** Learners may only read, generate, submit, or chat against **their own** `session_id`, `assignment_id`, and `conversation_id` records. Cross-user access returns `403 Forbidden`.
- **`BR-03` (Duplicate Registration):** Registering an existing username returns `409 Conflict` without overwriting credentials.
- **`BR-04` (Automatic Profile Bootstrap):** First login or registration automatically ensures a default `UserProfile` row exists in Postgres `profiles`.

### 3.2 Security & Zero-Secret Policy
- **`BR-05` (Zero `.env` Runtime):** No container may read a `.env` file at runtime; all secrets (`NVIDIA_API_KEY`, `GROQ_API_KEY`, `DB_PASSWORD`, `JWT_SECRET`, `CORS_ORIGINS`) come strictly from HashiCorp Vault via read-only AppRole mounts (`/vault/auth:ro`).
- **`BR-06` (Least-Privilege AppRoles):** `db` reads only `postgres`; `FILES` reads `postgres`, `storage`, `services`; `connectors` reads `postgres`, `storage`, `llm`, `services`; `agents`/`app` read/update `llm` and read `storage`/`services`; `jinvexa` UI has **zero Vault access**.
- **`BR-07` (Single Exposed Port):** In standard Compose deployment, **only** `jinvexa` publishes a host port (`3000:80`). Backend containers (`vault`, `db`, `FILES`, `connectors`, `agents`, `app`) remain internal-only on `jinvexa-net`.

### 3.3 Data Persistence Rules (Postgres vs `FILES`)
- **`BR-08` (Structured Data in Postgres):** Users, profiles, sessions (concepts, knowledge graphs, gap analysis, learning plans), lesson metadata, manifests, audio metadata, assignments, results, and progress **must** persist in the `db` PostgreSQL container (`db_data` volume).
- **`BR-09` (Binary & Generated Artifacts in `FILES`):** Raw uploads, generated `.txt`/`.md` lessons, Edge-TTS `.mp3` audio files, manifest files, and `mentoring_memory.db` SQLite history **must** persist in `FILES` (`files_data` volume). No runtime container writes persistent state to its own local container filesystem.
- **`BR-10` (Graceful JSON Fallback):** If Postgres is temporarily unreachable during `connectors` startup, `MemoryHandler` logs a warning and falls back to `FILES` JSON storage rather than crashing the container.

### 3.4 Discovery & Content Ingestion Rules
- **`BR-11` (Two Discovery Modes):** Learners can start a path via **Goal Mode** (natural-language goal) or **Reference Mode** (uploaded file `file://...`, web URL, or YouTube URL).
- **`BR-12` (Upload Safety & Limits):** Uploaded source files must be non-empty, bounded by Nginx `client_max_body_size 100M`, sanitized via `Path(filename).name`, and stored under `/data/jinvexa/uploads/`.
- **`BR-13` (Session-First Resume):** Every discovery start immediately persists a Postgres `sessions` row before running follow-up Q&A so interrupted discovery sessions can always be resumed from the dashboard.

### 3.5 LLM Provider, Failover & Rate-Limit Rules
- **`BR-14` (Primary + Automatic Backup):** `MultiProviderLLMClient` always calls **NVIDIA NIM** (`nvidia/nemotron-3.5-lightning-30b-a3b`) first and automatically fails over to **GroqCloud** (`openai/gpt-oss-20b`) on missing key, HTTP ≥ 400, network error, timeout, or empty `content`.
- **`BR-15` (Verified Active Models Only):** Model catalog (`Agents/jinvexa/config.yaml`) contains only live, verified models (Vision/OCR uses `nvidia/nemotron-3.5-super-vl-120b-a12b`). `nvidia/*` calls pass `chat_template_kwargs: {"enable_thinking": false}` to avoid reasoning-only empty content and cut latency from ~18s to ~1s.
- **`BR-16` (Rate-Limit Protection):** Concurrent LLM requests are throttled via `asyncio.Semaphore(3)` (and `Semaphore(2)` inside `DependencyAgent`), with automatic single retry using `Retry-After` / parsed wait time (capped at `4.5s`) on `HTTP 429` before failing over.

### 3.6 Course Generation, Classroom & Media Rules
- **`BR-17` (Plan Required Before Generation):** Course generation (`POST /courses/{session_id}/generate`) requires a completed `learning_plan` on the session.
- **`BR-18` (Same-Origin Audio Streaming):** Audio narration plays strictly through `/api/v1/jinvexa/media/audio/{filename}` (proxied by Nginx → `app` → `FILES`), setting `audio/mpeg` and `Accept-Ranges: bytes`.
- **`BR-19` (Lesson Completion Tracking):** Lesson completion state persists cleanly in the UI (and should sync to profile/progress) with Coursera-style module progress bars and `"Mark Complete & Next"` flow.

### 3.7 Assessment, Grading & Certificate Rules
- **`BR-20` (Course Required for Assessments):** Assignments can only be generated once a course manifest (`watch_order`) exists for the session.
- **`BR-21` (Hybrid Grading):** Multiple-choice questions are scored deterministically; written short answers are evaluated by `AssignmentEvaluatorAgent` returning rubric scores and actionable feedback. Submitting an assignment automatically updates user progress.
- **`BR-22` (Certificate Eligibility):** Certificate status on `/accomplishments` derives dynamically from `/api/v1/jinvexa/certificates` and reflects real graded results persisted in Postgres.

### 3.8 Operational & Lifecycle Rules
- **`BR-23` (No Unnecessary Recreations):** Normal startup (`.\start.ps1` / `./start.sh`) runs `docker compose up -d` (no `--build`, no force-recreate).
- **`BR-24` (Targeted Changes Only):** Code changes rebuild only the affected service (`build <svc> --no-deps`); Vault secret updates restart only dependent services (`restart connectors agents app`); Compose edits recreate only the affected service (`recreate <svc>`).
- **`BR-25` (Data-Safe Stop):** Default stop (`.\stop.ps1` / `./stop.sh`) runs `docker compose stop`, keeping containers and all named volumes (`db_data`, `files_data`, `vault_data`, `vault_keys`) intact.

---

## 4. Business Scenarios & Edge Cases

| ID | Scenario | Trigger / Actor | Expected System Behavior |
|---|---|---|---|
| **`S-01`** | **Happy Path: Goal → Certificate** | Learner enters goal `"FastAPI async"`, answers Q&A, generates course, reads & listens to lessons, submits assignment | Session saved in Postgres → Plan built → Lessons & `.mp3` saved in `FILES` → Classroom streams audio over `:3000` → AI grades assignment → Progress & certificate status updated |
| **`S-02`** | **Reference PDF / Image Upload (Vision OCR)** | Learner drags scanned PDF/PNG into `/explore/new` | Nginx allows up to 100MB → `app` uploads bytes to `FILES/uploads` → `connectors` runs Vision OCR (`nvidia/nemotron-3.5-super-vl-120b-a12b`) → concepts extracted → Q&A starts |
| **`S-03`** | **Website / YouTube Ingestion** | Learner pastes URL or YouTube link | `connectors` uses Playwright/Chromium or `youtube-transcript-api` → extracts content → builds tailored roadmap |
| **`S-04`** | **NVIDIA NIM 429 / Outage Failover** | Primary NIM returns `429`, `500`, timeout, or empty `content` | `MultiProviderLLMClient` retries `429` once briefly, then automatically fails over to **GroqCloud** (`openai/gpt-oss-20b`) with zero user-facing crash |
| **`S-05`** | **Interrupted Discovery Resume** | Learner closes browser after Question 2 of 4 | Dashboard lists session under `Discovery Drafts` (loaded from Postgres); clicking resumes cleanly at saved state |
| **`S-06`** | **Missing / Slow Audio Narration** | Lesson has `audio_url: null` or `.mp3` missing in `FILES` | Classroom renders full Markdown lesson cleanly with a graceful `"Audio unavailable"` banner (never breaks reader) |
| **`S-07`** | **Cross-User Unauthorized Access** | User A requests User B's `session_id` or `assignment_id` | `app` BFF ownership check returns `403 Forbidden`; UI redirects safely with error toast |
| **`S-08`** | **Expired / Missing JWT** | Browser token expires or is cleared | BFF returns `401 Unauthorized`; UI interceptor clears `localStorage` and navigates to `/login` preserving intended path |
| **`S-09`** | **Vault Secret Rotation** | Operator updates `NVIDIA_API_KEY` or `GROQ_API_KEY` in Vault | Operator runs `.\start.ps1 restart connectors agents app` (zero rebuild); new keys take effect immediately |
| **`S-10`** | **Single-Service Hotfix** | Developer edits React UI or one Agent prompt | `.\start.ps1 build jinvexa` (or `build agents`) updates **only** that container; `db`, `vault`, `FILES`, and other services stay live |
| **`S-11`** | **Fresh Clone Bootstrap** | New dev clones `PLATFORM-img` (`jinvexa`) on a clean host | `.\start.ps1` auto-clones `ECHELONTECH-ORGANISATION/Jinvexa`, creates Vault keys/AppRoles/Postgres schema, seeds default users, and launches on `:3000` |
| **`S-12`** | **Container Restart Persistence** | `db`, `FILES`, or `vault` restarts or host reboots | All Postgres rows (`db_data`), generated files/audio/SQLite (`files_data`), and Vault secrets (`vault_data`, `vault_keys`) survive intact |

---

## 5. Phased End-to-End Build Plan

### Phase 0 — Container & Single-Port Foundation ✅ *Completed*
- Multi-stage `Jinvexa/Dockerfile` (`node:22-alpine` → `nginx:1.27-alpine`) + `nginx.conf` (`/api/` → `app:8000`, `/api/health` → `app:8000/health`, `/ui-health` → `200`).
- `jinvexa` service exposed on **single port `3000:80`**; all backend services internal-only.
- Starter React 19 + Vite + TypeScript + Tailwind shell with live health indicator & JWT login.

### Phase 1 — FastAPI BFF, Postgres `db` & Lifecycle Scripts ✅ *Completed*
- `App/jinvexa/security.py` (Vault-backed HS256 JWT + CORS), `App/jinvexa/router.py` (30 OpenAPI routes under `/api/v1/jinvexa/*`), `FilesProxyClient` `.mp3` streaming.
- Local PostgreSQL 17 `Db/` container with Vault AppRole auth (`secret/jinvexa/postgres`) replacing MongoDB Atlas.
- Targeted `start.ps1`/`start.sh` and `stop.ps1`/`stop.sh` + `vault/VAULT_SETUP.md`.
- Feature branch `jinvexa-vinayc` created from `jinvexa`.

### Phase 2 — Coursera Design System, App Shell & My Learning Dashboard *(Next)*
**Target Routes:** `/login`, `/register`, `/`
- **Install UI packages in `D:\Jinvexa\Jinvexa/`:** `zustand`, `react-markdown`, `remark-gfm`, `rehype-highlight`, `rehype-katex`, `katex`, `@xyflow/react`, `recharts` (optional for progress ring/chart).
- **Build shared layout & state:**
  - `src/stores/authStore.ts` (JWT, user info, auto-logout on `401`)
  - `src/stores/audioStore.ts` (active lesson track, playback speed `0.75x–2x`, play/pause)
  - `src/components/layout/TopNavbar.tsx` (logo, `+ Create Path` CTA, global search, AI Brain provider pill + quick model popover, Mentor button, user avatar menu)
  - `src/components/layout/ProtectedRoute.tsx`
- **Build pages:**
  - `src/features/auth/LoginPage.tsx` & `RegisterPage.tsx` (Coursera split-panel auth + first-time preference onboarding modal)
  - `src/features/dashboard/MyLearningPage.tsx` (Resume Hero Banner, 4 KPI cards, filter tabs `All / In Progress / Completed / Discovery Drafts`, Course Cards grid with phase counts & CTAs)
- **Acceptance Criteria:** Auth persists across reload; `401` redirects cleanly; dashboard accurately categorizes draft vs generated courses from `GET /courses` and `GET /stats`.

### Phase 3 — Discovery Studio & Interactive Knowledge Graph
**Target Route:** `/explore/new`
- **Build 4-step wizard (`CreatePathPage.tsx`):**
  1. **Input Mode Selector:** Goal prompt + example chips **or** Reference drag-and-drop uploader (`multipart` → `POST /discovery/upload`, max 100MB) / URL / YouTube input (`POST /discovery/reference/start`).
  2. **Extraction & Concepts Preview:** Shows extracted source type, char count, and parsed concept list.
  3. **Interactive Discovery Q&A:** Progress indicator (`Question X of Y`), clickable option chips + custom input, `"Skip & Build Plan"` action (`POST /discovery/answer`).
  4. **Personalized Syllabus Preview:** Displays Phases `1..N`, estimated hours, gap analysis, interactive **Knowledge Graph DAG** (`KnowledgeGraphView.tsx` via `@xyflow/react`), and **`Generate Full Course`** CTA (`POST /courses/{session_id}/generate`).
- **Acceptance Criteria:** Both Goal and Reference modes create Postgres sessions, survive reload/resume (`S-05`), and route cleanly to `/learn/:sessionId` after course generation.

### Phase 4 — Course Overview & 3-Pane Coursera Classroom Player
**Target Routes:** `/learn/:sessionId`, `/learn/:sessionId/lesson/:lessonIndex`
- **Build Course Overview (`CourseOverviewPage.tsx`):**
  - Hero header (`main_topic`, mode badge, estimated hours, `"Start / Resume"` CTA).
  - Sub-tabs: `Syllabus (Modules)` · `Knowledge Graph` · `Assessments` · `Course Info`.
  - Expandable `PhaseAccordion.tsx` listing reading/audio lessons and linked graded assignments.
  - Right sticky sidebar: Progress Card, Gap Analysis Card, Quick Mentor CTA.
- **Build Signature 3-Pane Classroom Player (`ClassroomPlayerPage.tsx`):**
  - Left collapsible course outline (`280px`) with active Cobalt border and completion checkmarks.
  - Center reader (`780px` reading measure): Breadcrumbs, **`AudioLessonBar.tsx`** (Edge-TTS `.mp3` player via `/api/v1/jinvexa/media/audio/{filename}?token=...`, speed selector, scrub timeline), **`MarkdownLesson.tsx`** (`react-markdown`, GFM, syntax highlighting, copy button, KaTeX math), `Previous` / `Mark Complete & Next` controls.
  - Right toggleable AI Mentor drawer (`360px`, `mode="session"` scoped to `session_id`).
- **Acceptance Criteria:** Lessons render clean Markdown + code; audio streams over port `:3000` with seek & speed controls; missing audio falls back gracefully (`S-06`).

### Phase 5 — Graded Assessments, Accomplishments & Certificates
**Target Routes:** `/learn/:sessionId/assignment/:assignmentId`, `/accomplishments`
- **Build Assessment Runner (`AssignmentPage.tsx`):**
  - `"Generate Assignment"` trigger when none exists (`POST /courses/{session_id}/assignments/generate`).
  - Section A: MCQ radio cards; Section B: written short-answer textareas; confirmation dialog on submit (`POST /assignments/{assignment_id}/submit`).
  - **Graded Results View:** Score %, letter grade badge, pass/fail banner, per-question correctness, and AI Evaluator rubric feedback.
- **Build Accomplishments (`AccomplishmentsPage.tsx`):**
  - Printable Coursera-style **`CertificateCard.tsx`** driven by `GET /certificates`.
  - Full assignment score history table from `GET /progress`.
- **Acceptance Criteria:** End-to-end MCQ + written submission persists in Postgres `results`/`progress` and updates certificate eligibility immediately.

### Phase 6 — Global AI Mentor Hub, Settings, Polish & Verification
**Target Routes:** `/mentor`, `/settings`
- **Build `MentorHubPage.tsx`:** Left rail conversation history (grouped `SESSION` vs `FULL`), new conversation button, mode toggle, rich Markdown chat canvas with starter chips.
- **Build `SettingsPage.tsx`:** Edit learner profile (`preferred_depth`, `learning_pace`, `preferred_language`), inspect `known_concepts`, and **AI Model Switcher** reading `GET /models` + `POST /models/select` (shows `NVIDIA NIM` / `GroqCloud` configured status badges — never raw keys).
- **Hardening & QA:**
  - React Error Boundaries, skeleton loaders, toast notifications, responsive mobile drawer for classroom outline.
  - End-to-end live Chromium browser verification covering `S-01` through `S-10`.

---

## 6. API-to-UI Traceability Matrix

| React Route | App BFF Endpoint(s) (`/api/v1/jinvexa/...`) | Upstream Container(s) | Storage |
|---|---|---|---|
| `/login`, `/register` | `POST /auth/login`, `POST /auth/register` | `connectors`, `vault` | Postgres `users`, `profiles` |
| `/` | `GET /auth/me`, `GET /courses`, `GET /stats`, `GET /models` | `connectors`, `agents` | Postgres `sessions`, `progress` |
| `/explore/new` | `POST /discovery/upload`, `POST /discovery/goal/start`, `POST /discovery/reference/start`, `POST /discovery/answer`, `POST /courses/{id}/generate` | `connectors`, `agents`, `FILES` | Postgres `sessions`, `FILES/uploads` |
| `/learn/:sessionId` | `GET /courses/{id}/curriculum`, `GET /courses/{id}/assignments`, `GET /courses/{id}/status` | `connectors`, `agents` | Postgres `manifests`, `assignments` |
| `/learn/:sessionId/lesson/:idx` | `GET /courses/{id}/lessons/content`, `GET /media/audio/{file}`, `POST /mentoring/chat` | `connectors`, `FILES`, `agents` | `FILES/lessons`, `FILES/audio`, `FILES/mentoring` |
| `/learn/:sessionId/assignment/:aid` | `POST /courses/{id}/assignments/generate`, `GET /assignments/{aid}`, `POST /assignments/{aid}/submit` | `connectors`, `agents` | Postgres `assignments`, `results`, `progress` |
| `/mentor` | `POST /mentoring/chat`, `GET /mentoring/conversations`, `GET /mentoring/conversations/{cid}` | `agents`, `connectors`, `FILES` | `FILES/mentoring/mentoring_memory.db` |
| `/accomplishments` | `GET /progress`, `GET /certificates` | `agents`, `connectors` | Postgres `results`, `progress` |
| `/settings` | `GET/PUT /profile`, `GET /models`, `POST /models/select` | `connectors`, `agents`, `vault` | Postgres `profiles`, Vault `secret/jinvexa/llm` |

---

## 7. Non-Functional Requirements

- **Security:** Zero plaintext secrets in repo or browser; JWT HS256 expiry (`24h`); strict `user_id` ownership checks; Nginx `client_max_body_size 100M`; `Path.name` sanitization on uploads/media.
- **Performance:** Nginx static asset caching; `proxy_read_timeout 300s` for course generation; NVIDIA NIM `enable_thinking: false` (~1s per call); GroqCloud backup (~0.5s); bounded concurrency semaphores.
- **Reliability:** Docker `healthcheck` + `restart: unless-stopped` on all 7 containers; automatic Vault unseal on restart; JSON fallback if Postgres unreachable; LLM 429 retry + automatic provider failover.
- **Maintainability:** Strict container separation, auto-discovered `<product>/router.py` modules, YAML + Markdown agent definitions, targeted `start.ps1`/`start.sh` scripts, and separate UI vs platform GitHub repositories.

---

## 8. Branching, Release & Verification Strategy

- **Platform Repo (`ECHELONTECH-ORGANISATION/PLATFORM-img`):**
  - `main` — Clean product-free platform blueprint (`vault`, `Db`, `Files`, `Connectors`, `Agents`, `App`).
  - `jinvexa-vinayc` → PR → `jinvexa` → `Ai-stage` (testing) → `Ai-prod` (production).
- **UI Repo (`ECHELONTECH-ORGANISATION/Jinvexa`):**
  - Develop features on `main` (or feature branches PR'd into `main`); rebuild only the UI container with `.\start.ps1 build jinvexa`.
- **Definition of Done (per Phase):**
  1. TypeScript compiles cleanly (`tsc -b && vite build`) with zero errors.
  2. Targeted container rebuild succeeds and reports `healthy`.
  3. All flows verified through single port `http://localhost:3000` (zero backend ports opened).
  4. Zero secrets or `.env` files in git (`nvapi-`, `gsk_`, passwords).
  5. Changes committed and pushed to private organization repo(s) with updated READMEs if contracts changed.
