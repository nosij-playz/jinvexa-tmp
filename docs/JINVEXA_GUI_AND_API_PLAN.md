# Jinvexa — Coursera-Style React Web GUI & FastAPI Gateway Blueprint

> **GUI Repository & Local Folder:** [`ECHELONTECH-ORGANISATION/Jinvexa`](https://github.com/ECHELONTECH-ORGANISATION/Jinvexa) (`PRIVATE` — standalone repo located locally at `D:\Jinvexa\Jinvexa/`, ignored from `PLATFORM-img`)  
> **Platform Backend Repository:** [`ECHELONTECH-ORGANISATION/PLATFORM-img`](https://github.com/ECHELONTECH-ORGANISATION/PLATFORM-img) (`jinvexa` branch, `PRIVATE`)  
> **Container Topology:** `jinvexa` (Web UI container, **single exposed browser port `:3000`**) → `app` (`FastAPI` BFF on internal `jinvexa-net:8000`) → `agents` (`:8001`), `connectors` (`:8002`), `FILES` (`:8003`), `vault` (`:8200`)

---

## 1. Executive Summary & Target Architecture

Previously, `App/jinvexa/app.py` exposed Jinvexa only as an interactive terminal CLI while `App/server.py` only exposed `/health`. To deliver a full **Coursera-grade web learning experience**, the platform adds a dedicated Web UI container named **`jinvexa`** while keeping `App` as a pure **FastAPI Backend-for-Frontend (BFF)**:

1. **Single Exposed Port for End Users (`jinvexa` UI Container on `:3000`):**
   - Users open **only one URL/port** (`http://localhost:3000`).
   - Nginx inside the `jinvexa` container serves the compiled React SPA (`/` and client-side routes) and reverse-proxies all `/api/...` traffic (including streamed `.mp3` audio and lesson Markdown) internally over `jinvexa-net` to `http://app:8000`.
   - Internal backend containers (`app`, `agents`, `connectors`, `FILES`, `vault`) do not need to be accessed directly by the browser.
2. **`.mp3` Audio & Generated Files Stay in `FILES` Container:**
   - All generated `.md` lessons, Edge-TTS `.mp3` audio files, uploaded documents, manifests, and mentoring SQLite DBs remain stored inside the `FILES` container (`/data/jinvexa/...`).
   - The React UI loads audio/files through same-origin `/api/v1/jinvexa/media/...` routes on the `jinvexa` container → `app` (`:8000`) → `FILES` (`:8003`).
3. **Separate GitHub Repo, Same Local Compose Workspace:**
   - On GitHub, `ECHELONTECH-ORGANISATION/Jinvexa` stands completely separate from `ECHELONTECH-ORGANISATION/PLATFORM-img`.
   - Locally, the web repo sits in `D:\Jinvexa\Jinvexa\` (gitignored by `PLATFORM-img`'s `.gitignore`) and builds cleanly into `docker-compose.yml` as container **`jinvexa`**.
4. **React + TypeScript SPA (`ECHELONTECH-ORGANISATION/Jinvexa`)** implements a structured, Coursera-inspired academic interface featuring:
   - **My Learning Home** (resume hero, in-progress/completed course cards, progress KPIs)
   - **Discovery Studio** (Goal-Based & Reference-Based learning via PDF/DOCX/Image Vision OCR, Web URL, and YouTube links)
   - **3-Pane Coursera Classroom Player** (collapsible syllabus outline, rich Markdown reader + persistent Edge-TTS audio narrator, docked AI Mentor copilot)
   - **Graded Assessments & Certificates** (MCQ + AI-evaluated written exams, detailed rubric feedback, certificate eligibility)
   - **AI Brain & Provider Settings** (Vault-backed **NVIDIA NIM** primary + **GroqCloud** backup model switcher with zero keys ever exposed to the browser)

```mermaid
flowchart LR
    Browser["Browser (Only Port :3000)\nhttp://localhost:3000"] -->|"SPA + Same-Origin /api/*"| WebUI["jinvexa Container (Nginx :80 -> :3000)\nReact Web UI"]

    subgraph PlatformNetwork["Docker Internal Network (jinvexa-net)"]
        WebUI -->|"proxy_pass /api/ -> app:8000"| AppAPI["app (:8000) — FastAPI BFF"]
        AppAPI -->|"/jinvexa/* Agents"| Agents["agents (:8001)\nNVIDIA NIM + GroqCloud"]
        AppAPI -->|"/jinvexa/* Connectors & Auth"| Connectors["connectors (:8002)\nMongoDB + Vision OCR + TTS"]
        AppAPI -->|"Stream .mp3 / Generated Files"| Files["FILES (:8003)\nLessons, Audio, Uploads, SQLite"]
        AppAPI -->|"AppRole Auth"| Vault["vault (:8200)\nSecrets & LLM Config"]
        Agents --> Connectors
        Connectors --> Files
        Agents --> Vault
        Connectors --> Vault
    end
```

### Key Architectural Invariants
- **Single Public Port (`:3000`):** End users interact solely with the `jinvexa` container port (`3000`). Same-origin Nginx proxying (`/api/*` → `http://app:8000`) eliminates browser CORS friction and shields internal backend containers.
- **Zero `.env` Secrets in Runtime:** All credentials (`NVIDIA_API_KEY`, `GROQ_API_KEY`, `DB_*`, JWT signing secret) remain inside HashiCorp Vault; the React build uses relative `/api/v1/jinvexa` by default (with optional `VITE_API_BASE_URL` override for standalone Vite dev).
- **Separate Repos, Unified Compose:** `D:\Jinvexa\Jinvexa/` tracks `ECHELONTECH-ORGANISATION/Jinvexa` independently and is excluded from `PLATFORM-img` via `.gitignore`.
- **CLI Backwards Compatibility:** Existing `App/jinvexa/app.py` continues to work unchanged for developer/terminal diagnostics while sharing `App/jinvexa/clients.py`.

---

## 2. `App` Container Upgrade: FastAPI BFF Specification (`App/jinvexa/router.py`)

### 2.1 Gateway Infrastructure (`App/server.py`)
- Add `CORSMiddleware` configured from Vault (`secret/jinvexa/services` -> `CORS_ORIGINS` / localhost dev origins `http://localhost:5173`, `http://localhost:3000`).
- Issue **HMAC-SHA256 / JWT Bearer tokens** on login (signing key read from Vault `secret/jinvexa/services` or auto-generated per cluster in Vault), attaching `current_user: {user_id, username}` via FastAPI `Depends(get_current_user)`.
- Normalize error responses into a consistent envelope (`{"detail": "...", "code": "..."}`) with proper HTTP status codes (`401`, `404`, `422`, `502`, `503`).
- Mount `App/jinvexa/router.py` at `/api/v1/jinvexa` while preserving `/health`.

### 2.2 Complete FastAPI Endpoint Contract

| Domain | Method & Path (on `App :8000`) | Upstream Service(s) | Purpose & Key Payload / Response |
|---|---|---|---|
| **Health** | `GET /health` | `files`, `connectors`, `agents`, `vault` | Platform readiness & downstream dependency health |
| **Auth** | `POST /api/v1/jinvexa/auth/login` | `connectors /jinvexa/auth/authenticate` | `{username, password}` → `{access_token, token_type, user: {user_id, username}}` |
| **Auth** | `POST /api/v1/jinvexa/auth/register` | `connectors /jinvexa/auth/users` | `{username, password}` → creates user & initializes default `UserProfile` |
| **Auth** | `GET /api/v1/jinvexa/auth/me` | `connectors /profiles/{id}`, `/stats/user/{id}` | Authenticated learner profile + high-level stats |
| **Profile** | `GET /api/v1/jinvexa/profile` | `connectors /jinvexa/profiles/{user_id}` | Known concepts, goals, `preferred_depth`, `preferred_language`, `learning_pace` |
| **Profile** | `PUT /api/v1/jinvexa/profile` | `connectors /jinvexa/profiles/{user_id}` | Update learner preferences & known concepts |
| **Stats** | `GET /api/v1/jinvexa/stats` | `connectors /jinvexa/stats/user/{user_id}` | `{total_sessions, total_conversations}` + assignment summary |
| **Discovery** | `POST /api/v1/jinvexa/discovery/goal/start` | `agents /jinvexa/discovery/goal/start` | `{goal}` → `{session_id, conversation, questions, concepts?}` |
| **Discovery** | `POST /api/v1/jinvexa/discovery/upload` | `connectors /jinvexa/files/uploads` | `multipart/form-data` file upload → `{file_id, source: "file://...", filename, size}` |
| **Discovery** | `POST /api/v1/jinvexa/discovery/reference/start` | `connectors /extract` + `agents /discovery/reference/start` | `{source}` (URL, YouTube URL, or `file://...`) → `{extracted_preview, session_id, conversation, questions}` |
| **Discovery** | `POST /api/v1/jinvexa/discovery/answer` | `agents /jinvexa/discovery/answer` | `{session_id, answer, question_index}` → `{type: "next_question" | "plan_ready", question?, plan?, progress}` |
| **Discovery** | `POST /api/v1/jinvexa/discovery/continue` | `agents /jinvexa/discovery/continue` | `{session_id, message}` → free-form follow-up inside discovery session |
| **Sessions** | `GET /api/v1/jinvexa/sessions` | `connectors /jinvexa/sessions/user/{user_id}` | List learner's sessions sorted by `last_accessed` |
| **Sessions** | `GET /api/v1/jinvexa/sessions/{session_id}` | `agents /jinvexa/discovery/session/{id}/summary` | Full session summary (concepts, `knowledge_graph`, `gap_analysis`, `learning_plan`) |
| **Courses** | `GET /api/v1/jinvexa/courses` | `agents /teaching/sessions` + `connectors /files/manifests/{id}` | Lists learner's courses enriched with manifest lesson counts & status |
| **Courses** | `POST /api/v1/jinvexa/courses/{session_id}/generate` | `agents /jinvexa/teaching/generate` | Generates all phase lessons & audio narration for `session_id` |
| **Courses** | `GET /api/v1/jinvexa/courses/{session_id}/status` | `agents /jinvexa/teaching/status/{session_id}` | Generation progress / lesson availability status |
| **Courses** | `GET /api/v1/jinvexa/courses/{session_id}/curriculum` | `connectors /jinvexa/files/manifests/{session_id}` | Returns structured Coursera syllabus (`main_topic`, `watch_order`, phases, audio & text file keys) |
| **Classroom** | `GET /api/v1/jinvexa/courses/{session_id}/lessons/content` | `connectors /jinvexa/files/lessons/read` | Query `?lesson_file=...` → `{content, format: "markdown"}` |
| **Media** | `GET /api/v1/jinvexa/media/audio/{filename:path}` | `FILES /files/jinvexa/audio/{filename}` | Streams `.mp3` audio bytes with `audio/mpeg` content type for HTML5 `<audio>` player |
| **Assessments** | `POST /api/v1/jinvexa/courses/{session_id}/assignments/generate` | `agents /jinvexa/assignments/generate` | Generates MCQ + written assessment (`assignment_id`, `questions`) |
| **Assessments** | `GET /api/v1/jinvexa/courses/{session_id}/assignments` | `connectors /jinvexa/assignments/session/{session_id}` | List generated assignments for a course |
| **Assessments** | `GET /api/v1/jinvexa/assignments/{assignment_id}` | `connectors /jinvexa/assignments/{assignment_id}` | Fetch assignment questions (for resume or review) |
| **Assessments** | `POST /api/v1/jinvexa/assignments/{assignment_id}/submit` | `agents /assignments/evaluate` + `/progress/{id}/save` | `{user_answers}` → `{scores, detailed_feedback, grade, passed}` |
| **Progress** | `GET /api/v1/jinvexa/progress` | `agents /jinvexa/assignments/progress/{user_id}` | Assignment scores, totals, averages |
| **Progress** | `GET /api/v1/jinvexa/certificates` | `agents /jinvexa/assignments/certificate/{user_id}` | Certificate eligibility & earned credentials |
| **Mentoring** | `POST /api/v1/jinvexa/mentoring/chat` | `agents /jinvexa/mentoring/chat` | `{message, mode: "session"|"full"|"general", session_id?, conversation_id?}` |
| **Mentoring** | `GET /api/v1/jinvexa/mentoring/conversations` | `agents /jinvexa/mentoring/conversations/{user_id}` | List learner's past AI Mentor conversations |
| **Mentoring** | `GET /api/v1/jinvexa/mentoring/conversations/{conv_id}` | `agents` + `connectors /mentoring/conversations/{id}/messages` | Conversation metadata + full ordered message history |
| **System / AI** | `GET /api/v1/jinvexa/models` | `agents /jinvexa/models` | Active model, `nvidia_configured`, `groq_configured`, available models & capabilities |
| **System / AI** | `POST /api/v1/jinvexa/models/select` | `agents /jinvexa/models/select` | `{model_name}` → switches active Vault-persisted LLM model |

---

## 3. Coursera-Inspired Design System (`ECHELONTECH-ORGANISATION/Jinvexa`)

### 3.1 Visual Language & Tokens
Inspired directly by Coursera's high-trust academic aesthetic — crisp typography, generous whitespace, high-contrast scannable hierarchy, and zero visual clutter:

| Token | Value | Usage |
|---|---|---|
| **Primary Brand (`--color-cobalt`)** | `#0056D2` (hover `#00419E`) | Primary CTAs (`Resume Lesson`, `Enroll / Generate Course`, `Submit`) |
| **Cobalt Tint (`--color-cobalt-soft`)** | `#EBF3FE` | Active sidebar lesson highlight, skill pills, active tab indicator |
| **Canvas Background** | `#F5F7F8` | Dashboard and syllabus page backgrounds |
| **Surface Card** | `#FFFFFF` | Lesson reader sheet, cards, header, modals (`1px solid #E5E7EB`, `border-radius: 8px`) |
| **Primary Ink** | `#1F2937` | Headings and lesson body copy (`#0F172A` for titles) |
| **Secondary Ink** | `#4B5563` | Module subtitles, metadata, timestamps |
| **Mastery / Success** | `#0E8345` (bg `#ECFDF5`) | Completed lessons, passed grades, certificate unlocked |
| **Skill Gap / Warning** | `#B45309` (bg `#FFFBEB`) | Knowledge gaps highlighted in discovery/syllabus |
| **AI Provider Accent** | `#76B900` (NVIDIA) / `#F55036` (Groq) | Subtle status dot in Model Switcher badge |
| **Typography** | `Inter` (UI) · `Source Serif 4` or `Inter` (`68ch` measure) · `JetBrains Mono` (code blocks) | Academic readability |

### 3.2 Persistent App Shell
1. **Top Navigation Bar (`64px`, sticky):**
   - Left: **Jinvexa** wordmark + `"New Learning Goal"` primary button (`+ Create Path`).
   - Center: Global search input (`Search your courses, lessons, or concepts...`).
   - Right:
     - **AI Brain Pill:** Shows active provider/model (e.g., `NVIDIA · Nemotron 3.5`), opens quick model-switcher popover.
     - **Mentor Copilot Button:** Quick-opens `/mentor` or slide-over drawer.
     - **Profile Dropdown:** Preferences, Accomplishments, Sign Out.

---

## 4. Page-by-Page GUI Structure (Coursera Mirror)

### Page 1: Sign In & Onboarding (`/login`, `/register`)
- **Coursera Reference:** Clean split-panel academic auth page.
- **Left Panel:** Brand mission (`"Tell me what you want to become. I'll build your university."`), 3 highlight badges (*Personalized Syllabus*, *Interactive Audio + Markdown Classroom*, *AI Mentor & Graded Mastery*).
- **Right Panel:** Username + Password form (links to `/api/v1/jinvexa/auth/login` or `/register`), inline validation errors, demo/learner preference onboarding modal on first registration (`preferred_depth`, `learning_pace`, `preferred_language`).

### Page 2: My Learning Home Dashboard (`/`)
- **Coursera Reference:** Coursera `"Home"` / `"My Learning"` tab dashboard.
- **Sections:**
  1. **Welcome & Resume Hero Banner:** Displays most recently accessed active course (`main_topic`, current phase progress `%`, `"Continue Learning"` primary button jumping straight to the Classroom Player).
  2. **Learning KPIs Row (4 compact stat cards):** Active Courses, Completed Lessons, Assignment Average (`%`), Certificate Eligibility (`Eligible / In Progress`).
  3. **Filter Tabs:** `All Courses` · `In Progress` · `Completed` · `Discovery Drafts`.
  4. **Course Cards Grid (3-col desktop, 1-col mobile):**
     - Thumbnail header strip with domain color & mode badge (`Goal-Based` or `Reference-Based`).
     - Course Title (`main_topic`), Goal snippet, Phase count, Estimated hours, Progress bar.
     - Card footer CTAs: `Go to Course` (if generated) or `Generate Course` / `Resume Discovery` (if draft).

### Page 3: Create Learning Path Studio (`/explore/new`)
- **Coursera Reference:** Guided specialization onboarding + AI syllabus builder.
- **Layout:** Clean centered 4-step stepper (`1. Input` → `2. Extraction & Concepts` → `3. Discovery Q&A` → `4. Your Syllabus`).
- **Step 1 — Input Selector (2 clean tabs):**
  - **Goal-Based Tab:** Large prompt field (`"What do you want to learn or become?"`) + clickable example goal chips (`"FastAPI & Async Python"`, `"Kubernetes Networking"`, `"Transformer Architecture"`).
  - **Reference-Based Tab:** Drag-and-drop file dropzone (`.pdf`, `.docx`, `.png`, `.jpg`, `.txt` — triggers `/discovery/upload` with Vision OCR support) **or** Website URL / YouTube Link input.
- **Step 2 & 3 — Interactive Concept Map + Discovery Q&A:**
  - Left column (60%): Conversational Discovery Q&A interface with progress indicator (`Question 1 of 4`), quick-pick option buttons + free-text answer input, and a `"Skip remaining & Build Plan"` action.
  - Right column (40%): Live **Extracted Concepts & Interactive Prerequisite Graph** (`@xyflow/react` mini-DAG showing concepts and dependencies).
- **Step 4 — Generated Personalized Syllabus Preview:**
  - Shows **Estimated Hours**, **Identified Knowledge Gaps**, and numbered **Course Phases (`Phase 1..N`)**.
  - Primary CTA: **`Generate Full Course & Enter Classroom`** (triggers `POST /courses/{session_id}/generate` with loading progress feedback, then routes to `/learn/:sessionId`).

### Page 4: Course Overview & Syllabus (`/learn/:sessionId`)
- **Coursera Reference:** Coursera Course Home (`/learn/<slug>/home/welcome`).
- **Two-Column Layout:**
  - **Main Left Column (70%):**
    - Course Hero Header (Title, Mode badge, Goal, Total Hours, `"Start / Resume Next Lesson"` CTA).
    - **Sub-navigation Tabs:** `Syllabus (Modules)` · `Knowledge Graph` · `Assessments` · `Course Info`.
    - **Modules Accordion (`Phase 1`, `Phase 2`, ...):**
      - Collapsible module header (`Phase N: <title>`, lesson count, audio count, completion pill).
      - Module item rows (matching Coursera's exact icon + title + duration/type pattern):
        - 📖 **Reading + Audio Lesson** (`Topic Title`, `"Markdown Lesson · MP3 Audio Ready"`) → clicks into Classroom Player.
        - 📝 **Graded Course Assignment** (anchored under module/course end) → clicks into Assessment Workspace.
  - **Right Sticky Sidebar (30%):**
    - **Course Progress Card** (lessons viewed, estimated time remaining).
    - **Knowledge Gap Summary Card** (what you already knew vs skills targeted in this path).
    - **Quick AI Mentor Card** (`"Have a question about this course?"` → opens Session Mentor).

### Page 5: Coursera Classroom Player (`/learn/:sessionId/lesson/:lessonIndex`)
- **Coursera Reference:** Coursera Lesson View (`/learn/<slug>/lecture/...` & `/supplement/...`).
- **Signature 3-Pane Workspace:**
  1. **Left Collapsible Course Outline (`280px`):**
     - Module accordion matching Course Overview, highlighting the currently open lesson with a Cobalt left border bar and completion checkmark.
  2. **Center Learning Stage (scrollable, centered `780px` reading container):**
     - **Breadcrumb & Top Controls:** `< Course Syllabus  |  Phase N  >  Lesson Title` + `"Previous"` / `"Mark Complete & Next"` buttons.
     - **Docked Audio Lesson Player Card:** Plays the Edge-TTS generated `.mp3` via `GET /api/v1/jinvexa/media/audio/{filename}` (`Play/Pause`, `0.75x / 1x / 1.25x / 1.5x / 2x` speed selector, scrubbable timeline, elapsed/total duration).
     - **Rich Markdown Article Renderer:** Renders `GET /courses/{session_id}/lessons/content` with `react-markdown`, `remark-gfm`, syntax-highlighted code blocks with copy buttons, math rendering (`rehype-katex`), and clean spacing.
  3. **Right Collapsible AI Mentor Panel (`360px`, toggleable):**
     - Automatically scoped to `mode="session"` + `session_id` so the learner can ask questions while reading without leaving the lesson!

### Page 6: Graded Assessments & Evaluation (`/learn/:sessionId/assignment/:assignmentId`)
- **Coursera Reference:** Coursera Graded Quiz / Honor Assignment View.
- **Two Modes:**
  - **Take Assessment View:** Header showing course name, total questions, `"Generate New Assignment"` option if none exists; Section 1 (**Multiple Choice** radio cards), Section 2 (**Written Responses** textareas); sticky bottom submit bar (`"Submit for AI Grading"`).
  - **Graded Results View:**
    - Prominent **Score Banner** (`88% · Grade A · Passed` or `Needs Review`).
    - Question-by-question breakdown: user answer vs correct answer (MCQ) and **detailed AI Evaluator rubric feedback** (Written).
    - Links cleanly to `"Review Recommended Lesson"` or `"View Certificate Progress"`.

### Page 7: AI Mentor Hub (`/mentor`)
- **Coursera Reference:** Coursera Coach / Full-History Workspace.
- **Split Layout:**
  - **Left Rail (`280px`):** `"New Mentor Session"` button + mode toggle (`Course-Scoped (Session)` vs `Cross-Course (Full Memory)`) + saved SQLite conversation list showing topic badge and message count.
  - **Main Chat Canvas:** Message bubbles with rich Markdown code formatting, course context chips at top (`Topics: ...`, `Phases: ...`), prompt starter chips, and clear conversation button.

### Page 8: Accomplishments & System Settings (`/accomplishments`, `/settings`)
- **`/accomplishments`:**
  - Verified **Certificate of Completion Card** (unlocked dynamically from `/api/v1/jinvexa/certificates`, with print/PDF export support).
  - Full **Assignment History Table** (`Course`, `Assignment ID`, `Date`, `Score %`, `Grade`).
- **`/settings`:**
  - **Learner Profile Card:** Edit `preferred_depth` (`beginner` / `intermediate` / `advanced`), `learning_pace` (`relaxed` / `moderate` / `intensive`), `preferred_language`, and inspect `known_concepts`.
  - **AI Brain & Provider Control Card:** Live view of active provider (**NVIDIA NIM** primary / **GroqCloud** failover), Vault key health badges (configured `true/false` only — never raw keys), and one-click switching between verified models (`nvidia/nemotron-3.5-lightning-30b-a3b`, `minimaxai/minimax-m3.1-flash`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`).

---

## 5. React Repository Structure (`ECHELONTECH-ORGANISATION/Jinvexa`)

```text
Jinvexa/                               # Local folder D:\Jinvexa\Jinvexa/ -> ECHELONTECH-ORGANISATION/Jinvexa repo
├── README.md                          # Platform GUI architecture & API spec (this document)
├── Dockerfile                         # Multi-stage Node build -> Nginx Alpine runtime (`container_name: jinvexa`)
├── nginx.conf                         # Serves React SPA on :80 + proxies /api/* -> http://app:8000
├── package.json                       # React 19, Vite, TypeScript, Tailwind, shadcn/ui, TanStack Query, React Router
├── tsconfig.json
├── vite.config.ts                     # Dev proxy `/api` -> `http://localhost:8000`
├── .env.example                       # Optional VITE_API_BASE_URL (defaults to same-origin `/api/v1/jinvexa`)
├── index.html
└── src/
    ├── main.tsx
    ├── App.tsx                        # Router + AuthGuard + QueryClientProvider
    ├── api/
    │   ├── client.ts                  # Typed fetch/axios wrapper with JWT interceptor & 401 handler
    │   ├── types.ts                   # TypeScript interfaces matching App/jinvexa/router.py schemas
    │   ├── auth.api.ts
    │   ├── discovery.api.ts
    │   ├── courses.api.ts
    │   ├── assignments.api.ts
    │   ├── mentoring.api.ts
    │   └── models.api.ts
    ├── stores/
    │   ├── authStore.ts               # JWT token + current user state
    │   └── audioStore.ts              # Global lesson audio playback state & speed
    ├── components/
    │   ├── layout/
    │   │   ├── TopNavbar.tsx          # Coursera-style sticky header + AI Brain badge + search
    │   │   ├── AppShell.tsx
    │   │   └── ProtectedRoute.tsx
    │   ├── coursera/
    │   │   ├── CourseCard.tsx         # My Learning card with progress & mode badge
    │   │   ├── PhaseAccordion.tsx     # Collapsible syllabus module with reading/audio/quiz rows
    │   │   ├── AudioLessonBar.tsx     # Edge-TTS MP3 player with playback speed controls
    │   │   ├── MarkdownLesson.tsx     # Academic prose + code block + KaTeX renderer
    │   │   ├── KnowledgeGraphView.tsx # Interactive DAG visualization of prerequisites
    │   │   └── CertificateCard.tsx    # Printable Coursera-style completion certificate
    │   └── ui/                        # shadcn/ui primitives (Button, Card, Tabs, Dialog, Badge, Accordion, etc.)
    └── features/
        ├── auth/                      # LoginPage.tsx, RegisterPage.tsx
        ├── dashboard/                 # MyLearningPage.tsx
        ├── discovery/                 # CreatePathPage.tsx (Goal + Reference upload/URL + Q&A + Roadmap preview)
        ├── course/                    # CourseOverviewPage.tsx
        ├── classroom/                 # ClassroomPlayerPage.tsx (3-pane reader + audio + mentor drawer)
        ├── assignments/               # AssignmentPage.tsx (Exam runner + AI evaluation breakdown)
        ├── mentor/                    # MentorHubPage.tsx (Session + Full memory chat)
        ├── accomplishments/           # AccomplishmentsPage.tsx
        └── settings/                  # SettingsPage.tsx (Learner prefs + NVIDIA/Groq model switcher)
```

---

## 6. Phased Implementation Plan

### Phase 1 — Convert `App` Container to Full FastAPI Web API (`PLATFORM-img` `jinvexa` branch)
1. Upgrade `App/server.py` with CORS middleware, JWT utilities, and unified error handling.
2. Create `App/jinvexa/router.py` exposing all `/api/v1/jinvexa/*` endpoints documented in Section 2.2 (including `GET /media/audio/{filename}` streaming from `FILES`), while keeping `App/jinvexa/app.py` CLI intact.
3. Add `Jinvexa/` to `D:\Jinvexa\.gitignore` and wire the `jinvexa` UI service (`Dockerfile` + `nginx.conf`, single exposed host port `3000:80`) into `docker-compose.yml` + `start.ps1` / `start.sh` (only exposing `:3000` externally or keeping internal services internal).

### Phase 2 — Scaffold React + Nginx Container (`ECHELONTECH-ORGANISATION/Jinvexa`)
1. Initialize Vite + React + TypeScript + Tailwind + shadcn/ui + TanStack Query + React Router in `D:\Jinvexa\Jinvexa/` (`ECHELONTECH-ORGANISATION/Jinvexa`), plus multi-stage `Dockerfile` + `nginx.conf` (`/api/` → `http://app:8000`).
2. Build Coursera-inspired design tokens, `TopNavbar`, `Auth` pages, and `My Learning` Home dashboard wired to `/api/v1/jinvexa/auth/*`, `/courses`, `/stats`, and `/profile`.

### Phase 3 — Discovery Studio & Knowledge Graph
1. Build `/explore/new` supporting Goal-Based prompts, Reference uploads (`multipart`), Website/YouTube ingestion, interactive Q&A step, interactive Prerequisite Knowledge Graph (`KnowledgeGraphView`), and Generated Roadmap preview + Course Generation trigger.

### Phase 4 — Classroom Player, Audio Narration, Assessments & Mentor Copilot
1. Build Coursera Course Overview (`/learn/:sessionId`) and 3-pane Classroom Player (`/learn/:sessionId/lesson/:lessonIndex`) with Markdown renderer, Edge-TTS `AudioLessonBar`, and docked AI Mentor drawer.
2. Build Graded Assessment Workspace (MCQ + Written + AI Rubric feedback), Accomplishments/Certificates page, Global Mentor Hub (`/mentor`), and AI Model Switcher (`/settings`).

### Phase 5 — End-to-End Browser Verification
1. Launch `App` FastAPI container + React frontend dev/prod server and verify complete learner journey in live Chromium browser (login → goal discovery → course generation → lesson reading & audio playback → assignment grading → mentoring chat → model switch).
