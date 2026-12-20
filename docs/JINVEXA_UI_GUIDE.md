# Jinvexa Web UI — Complete Reference & Working Guide

**Repository:** `ECHELONTECH-ORGANISATION/Jinvexa` (branch `main`, latest commit `8f83950`)  
**Container:** `jinvexa` (multi-stage Docker: `node:22-alpine` → `nginx:1.27-alpine`, host port `3000:80`)  
**Core Rule:** **All learners** (personal & organisation) sign in at `/login`. **All admins** (`platform_admin`, `org_main_admin`, `org_sub_admin`, `org_viewer`) sign in at `/admin`. Internal infrastructure names are never exposed in the UI.

---

## 1. Tech Stack & Runtime Architecture

| Package | Version | Purpose |
|---|---|---|
| `react` / `react-dom` | `19.0.0` | Component rendering |
| `react-router-dom` | `7.2.0` | Client-side routing (`App.tsx`) |
| `@tanstack/react-query` | `5.66.0` | Server state caching, polling, mutations, invalidation |
| `zustand` | `5.0.3` | Lightweight persisted auth, learning progress, and audio state |
| `tailwindcss` | `3.4.17` | Design tokens & utility styling |
| `@xyflow/react` | `12.4.4` | Interactive prerequisite knowledge graph visualization |
| `react-markdown` + `remark-gfm` | `10.1.0` / `4.0.1` | Lesson prose, Mentor replies, Copilot Markdown responses |
| `lucide-react` | `0.475.0` | Consistent UI icon set |
| `vite` / `typescript` | `7.3.8` / `5.7.3` | Production build (`tsc -b && vite build`) |

### Directory Structure (`D:\Jinvexa\Jinvexa\src\`)
```text
src/
├── App.tsx                        # Complete route table & ErrorBoundary
├── index.css                      # Design utilities, animations, prose styles
├── api/
│   ├── client.ts                  # HTTP wrapper, auth headers, withTokenQuery()
│   ├── endpoints.ts               # v1 API wrappers (/api/v1/jinvexa/...)
│   ├── orgEndpoints.ts            # v2 Org API wrappers (/api/v2/org/...)
│   └── types.ts                   # Shared TypeScript interfaces
├── stores/
│   ├── authStore.ts               # Learner JWT & user profile (persisted)
│   ├── adminAuthStore.ts          # Admin JWT, role & org_id (persisted)
│   └── audioStore.ts              # Lesson completion map & audio player state
├── components/
│   ├── brand/JinvexaLogo.tsx      # Vector logo mark + display wordmark
│   ├── layout/
│   │   ├── AppShell.tsx           # TopNavbar + main container + Footer
│   │   ├── TopNavbar.tsx          # Frosted header, search, nav pills, user menu
│   │   ├── Footer.tsx             # Branded footer + Admin Console link
│   │   └── ProtectedRoute.tsx     # Redirects unauthenticated learners → /login
│   └── coursera/
│       ├── CourseCard.tsx         # Cover photo card, progress bar, delete confirm
│       ├── AudioLessonBar.tsx     # Narrated MP3 audio player bar
│       ├── KnowledgeGraphView.tsx # React Flow prerequisite graph
│       ├── MarkdownLesson.tsx     # GFM Markdown renderer (.jinvexa-prose)
│       └── ErrorBoundary.tsx      # Global React crash fallback
└── features/
    ├── auth/LoginPage.tsx
    ├── onboarding/OnboardingPage.tsx
    ├── dashboard/MyLearningPage.tsx
    ├── discovery/CreatePathPage.tsx
    ├── course/CourseOverviewPage.tsx
    ├── classroom/ClassroomPlayerPage.tsx
    ├── assignments/AssignmentPage.tsx
    ├── accomplishments/AccomplishmentsPage.tsx
    ├── mentor/MentorHubPage.tsx
    ├── settings/SettingsPage.tsx
    ├── admin/AdminLoginPage.tsx
    ├── admin/AdminPage.tsx
    └── org/
        ├── PlatformOrgsPanel.tsx
        ├── OrgAdminConsole.tsx
        ├── OrgSetupPage.tsx
        └── OrgJoinPage.tsx
```

---

## 2. Brand Identity & Design System

### 2.1 Logo & Favicon
- **Component:** `src/components/brand/JinvexaLogo.tsx`
- Gradient rounded-tile SVG prism mortarboard icon paired with a **left-aligned** (`items-start text-left`) `Plus Jakarta Sans` wordmark (`Jinv` in `#0B192C`, `exa` in `#0056D2`).
- Props: `size` (`sm` | `md` | `lg`), `subtitle` (e.g. `Learning Platform`, `Platform Governance`, `Unified Governance Console`, or org name), `showWordmark`, `inverted`.
- Matching inline SVG favicon & `<meta name="theme-color" content="#0056D2" />` in `index.html`.

### 2.2 Fonts & Tokens (`tailwind.config.js`, `index.css`)
- **Display (`font-display`):** `Plus Jakarta Sans` (weights 600–800) — applied to `h1–h3`, wordmark, and `.kpi-num`.
- **Body (`font-sans`):** `Inter` (weights 400–700).
- **Mono (`font-mono`):** `JetBrains Mono` (weights 400–500) — code blocks, setup URLs, access tokens.
- **Colors:** `cobalt` (`#0056D2`, scale `50`–`900`), `navy` (`#0B192C`), `canvas` (`#F4F6F9`), `mastery` (`#0E8345`), ink ramp (`ink-title #0F172A`, `ink #1F2937`, `ink-muted #526071`, `ink-subtle #6B7B8F`).
- **Component Classes:**
  - `.brand-gradient`: `linear-gradient(135deg, #0a2d73 0%, #0056d2 55%, #0284c7 100%)`
  - `.brand-mesh-bg`: Subtle radial light mesh for `/login` and `/admin` sign-in screens.
  - `.brand-hero-wash`: White-to-ice-blue gradient for hero cards.
  - `.glass-nav`: Frosted sticky top header (`backdrop-filter: blur(12px)`).
  - `.btn-brand` / `.btn-secondary` / `.input-brand`: Standardized buttons and focus-ring inputs.
  - `.kpi-num`: `tabular-nums` alignment so numeric counters never jitter.
  - `.jinvexa-prose`: Styled Markdown headings, code blocks (`#0f172a`), callout blockquotes (`#eef5ff` + `#0056d2` border), and bordered tables.
  - Animations: `.anim-fade-up`, `.anim-fade-in`, `.anim-slide-right`, `.jinvexa-card-hover` (automatically disabled under `prefers-reduced-motion: reduce`).

---

## 3. Navigation Shell & Global Behaviors

### 3.1 `TopNavbar.tsx`
- Sticky `68px` frosted header (`glass-nav`).
- **Left:** `JinvexaLogo` (links to `/`) + **`Create Path`** gradient CTA button (visible when logged in).
- **Center (when logged in):** Search form submitting to `/?q=<term>` (filters both My Learning paths and Free Catalog live).
- **Right (when logged in):** Nav pills (`My Learning`, `Mentor`, `Certificates`) with active state highlight, connectivity health dot (`healthApi.get` polled every `60s`: green = all healthy, amber = loading, red = unreachable), and profile dropdown (`Accomplishments`, `Profile Setup`, `Profile & Settings`, `Sign out` which calls `logout()` + `queryClient.clear()` → `/login`).
- **Right (when signed out):** `Admin Console` link → `/admin`.

### 3.2 `AppShell.tsx` & `Footer.tsx`
- Standard mode: centered `max-w-7xl` container + branded `Footer` (`JinvexaLogo`, quick links, `Admin Console` link, copyright, `Enterprise-Ready Private Workspace` badge).
- `fullWidth` mode (used by `ClassroomPlayerPage`): `h-screen overflow-hidden`, hides footer so lesson reader + sidebar + audio bar fill 100% of the viewport.

### 3.3 `CourseCard.tsx`
- Displays real internet cover photo (`withTokenQuery(course.cover_image_url)`) inside an `h-32` rounded header with smooth hover zoom (`group-hover:scale-105`) and dark bottom gradient scrim; falls back to cobalt/emerald gradient when no image exists.
- Badges: `GOAL-BASED` / `REFERENCE-BASED` (top-left), `COMPLETED` (emerald) or `COURSE EXPIRED` (red + grayscale card opacity `60%`).
- Body: title (`line-clamp-2`), goal snippet, metadata (`phases`, `lessons`, `hours`), and animated progress bar (`completedCount / total_lessons`).
- Footer: last-updated date, **Delete** trash button with inline `Yes / Cancel` confirmation (`coursesApi.delete`, **hidden** for shared free catalog courses where `is_free_catalog=true`), and dynamic CTA (`Start Learning` / `Resume Course` / `Review Course` / `Generate Course` / `Resume Discovery` / disabled `Course Expired`).

---

## 4. Learner Screens — Screen-by-Screen Working

### 4.1 `/login` & `/register` (`LoginPage.tsx`)
- Redirects automatically to `/` if a learner token already exists.
- **Sign In mode:** Calls `authApi.login(username, password)` → stores JWT in `authStore` → navigates to original target route (`location.state.from`) or `/`.
- **Create Account mode:** Fields: optional Full Name, Username (min 3 chars, `[a-zA-Z0-9._-]+`), Password (show/hide toggle + 4-bar strength meter checking length/uppercase/number/symbol), Confirm Password, workspace terms checkbox. Calls `authApi.register(username, password)` → saves optional profile → navigates to `/onboarding`.

### 4.2 `/onboarding` (`OnboardingPage.tsx`)
- 60-second personalization wizard collecting learner goals and preferences after account registration (also reachable from the navbar profile menu).

### 4.3 `/` — My Learning Dashboard (`MyLearningPage.tsx`)
- **Queries:** `["courses"]`, `["stats"]`, `["certificates"]`, `["catalog"]`, `["my-org-assignments"]`.
- **Hero Banner:** Automatically picks the first in-progress generated course (or draft) as the **Resume** target; shows `Resume Learning` + `New Learning Goal` CTAs alongside a 4-card KPI strip (`Total Paths`, `Lessons Done`, `Avg Score`, `Certificate`).
- **My Courses Tabs:** `All Courses`, `In Progress`, `Completed`, `Discovery Drafts` — filtered by `?q=` search query from `TopNavbar`.
- **Assigned Organisation Courses (if org learner):** Displays mandatory/optional courses & training assigned to the learner, their group, or their audience category.
- **Free Pre-Built Catalog:** Pre-seeded courses filterable by category pill (`All`, `AI & LLMs`, etc.).

### 4.4 `/explore/new` — Discovery Studio (`CreatePathPage.tsx`)
- Supports **two creation modes**:
  1. **Goal-Based:** Calls `discoveryApi.startGoal(goal)` to launch an interactive Q&A scoping session.
  2. **Reference-Based:** Uploads a document (`discoveryApi.upload(file)`) or passes a URL/source → calls `discoveryApi.startReference(source)`.
- Learner answers adaptive discovery questions (`discoveryApi.answer(sessionId, answer, questionIndex)`).
- Supports resuming draft discovery via `/explore/new?resume=<sessionId>` (`discoveryApi.sessionDetail`).
- Invalidates `["courses"]` once syllabus plan is ready.

### 4.5 `/learn/:sessionId` — Course Overview (`CourseOverviewPage.tsx`)
- **Queries:** `["curriculum", sessionId]`, `["course-assignments", sessionId]`.
- Shows course header, module-by-module syllabus breakdown, interactive **`KnowledgeGraphView`** (prerequisite concept DAG via React Flow), **Generate Course** button if only a plan exists (`coursesApi.generate`), and **Generate / Open Assignment** button (`assignmentsApi.generate` → navigates to `/learn/:sessionId/assignment/:assignmentId`).

### 4.6 `/learn/:sessionId/lesson/:lessonIndex` — Classroom Player (`ClassroomPlayerPage.tsx`)
- Uses `AppShell fullWidth`.
- **Queries:** `["curriculum", sessionId]`, `["lesson-content", sessionId, lessonFile]`.
- Left collapsible sidebar: module tree with checkmarks for completed lessons.
- Main pane: Markdown lesson rendered via `MarkdownLesson` + **`AudioLessonBar`** for narrated `.mp3` audio lessons.
- Bottom bar: Previous / Mark Complete & Next Lesson controls (updates `audioStore.completedLessons`).
- **Context-Aware Lesson AI Mentor Drawer:** Calls `mentoringApi.chat({ ... })` scoped to the active course & lesson, rendering replies in Markdown with quick prompt buttons.

### 4.7 `/learn/:sessionId/assignment/:assignmentId` — Graded Assessment (`AssignmentPage.tsx`)
- **Query:** `["assignment", assignmentId]`.
- Renders MCQ questions + written long-answer questions.
- Submit calls `assignmentsApi.submit(assignmentId, answers)` → displays scores, rubric feedback, and invalidates `["progress"]`, `["certificates"]`, and `["profile-stats"]`.

### 4.8 `/mentor`, `/accomplishments`, `/settings`
- **`MentorHubPage.tsx`:** Standalone AI Mentor chat interface across learning paths.
- **`AccomplishmentsPage.tsx`:** Queries `["progress"]` and `["certificates"]` to display earned certificates and completion scores.
- **`SettingsPage.tsx`:** Learner profile and workspace preferences editor.

---

## 5. Unified Admin Console (`/admin` & `/admin/login`)

`AdminPage.tsx` checks `useAdminAuthStore`:
- If unauthenticated → renders **`AdminLoginPage.tsx`** (`adminApi.login(username, password)`).
- If role is `org_main_admin`, `org_sub_admin`, or `org_viewer` → renders **`OrgAdminConsole.tsx`** inside a branded header displaying the org name, username pill, and `Sign Out`.
- If role is `platform_admin` / `admin` → renders the two-tab **Platform Governance Console**:

### 5.1 Platform Admin — Tab 1: Curated Courses & Quality (`AdminPage.tsx`)
- **Queries:** `["admin-curated"]`, `["admin-dags"]`.
- **Upload Form:** Document file, title, description, **category dropdown**, start date, expiry date, and course theme suggestion presets (`friendly`, `intense`, `topic focused`, `project based`, `beginner friendly`, `exam prep`). Submits `multipart/form-data` via `adminApi.uploadCurated(fd)`.
- **Course Table Actions:**
  - Status pills (`passed`, `approved`, `active`, `generating`, `pending_review`, `flagged`, `rejected`, `expired`).
  - **View Doc** modal (`adminApi.getCurated(id)`) + **Download** button.
  - **Generate / Regenerate Course** (`adminApi.generateCurated(id)` — invalidates `["catalog"]` so published courses appear immediately on learner dashboards).
  - **Recheck Quality** (`adminApi.recheckQuality(id)`).
  - **Chat about Doc** modal (`adminApi.chatCurated(id, question)` — RAG chatbot scoped to that document with source chunks & Markdown rendering).
  - **Delete** (`adminApi.deleteCurated(id)`).

### 5.2 Platform Admin — Tab 2: Organisations (`PlatformOrgsPanel.tsx`)
- **Query:** `["platform-orgs-summary"]` (auto-refreshes every `15s`).
- **Executive KPI Strip (4 cards):** `Organisations`, `Personal Users` (`org_id IS NULL`), `Org Learners`, `Courses & Training`.
- **Governance Info Banner:** Documents manual copy-link sharing and planned SSO/email delivery.
- **Onboard New Organisation Card:** Name, type (`company`, `sme`, `institute`, `college`), domain, main admin email, plan (`starter`, `standard`, `enterprise`), **User Quota**, **Course Quota**. Displays one-time copyable setup URL (`/setup/org/:token`) immediately after creation.
- **Organisation Registry Table:**
  - Live **Search**, **Status filter** (`all`, `active`, `invited`, `suspended`, `expired`), **Type filter**.
  - **Quota Progress Bars** (`learners / quota_users`, `courses+training / quota_courses`) — automatically turns **red** at ≥90%.
  - Row actions: **Setup Link** (reissue for `invited` orgs), **Suspend** (blocks logins & active JWTs immediately), **Reactivate** (restores full access), **Unlock Details** (opens Token-Gated Modal requiring an active `orgtok_...` token from the org's Main Admin via `X-Org-Access-Token`).

### 5.3 Organisation Admin Console (`OrgAdminConsole.tsx`)
Uses a branded hero banner, **Open Copilot** CTA, and 9 gradient pill tabs (filtered by RBAC role):

| Tab | Visible To | Key Capabilities & Modals |
|---|---|---|
| **Overview** | All org admins | 8 KPI cards (`Learners`, `Sub-Admins`, `Courses / Training`, `Published`, `Active Assignments`, `Total Time (min)`, `Completions`, `Risk Signals`) |
| **People** | Main Admin, Sub-Admin (scoped), Viewer | Manual add member (learner / sub-admin with department/category), CSV bulk import (row-level errors), **View Report** button → white-theme **Candidate Detailed Report Modal** (time spent vs expected, completions, active days, tab blurs/attempts, Strengths, Weaknesses, Learning Gaps, assigned courses, explainable Risk Signals), delete member |
| **Groups & Invites** | Main Admin, Sub-Admin (groups only) | Create cohorts, add members, generate/copy/revoke expiring public `/join/:token` URLs |
| **Documents** | Main Admin, Sub-Admin | Upload org-isolated PDF/DOCX/TXT reference docs with title & type (`course`/`training`) |
| **Courses & Training** | Main Admin, Sub-Admin | Generate org courses/training from org docs via RAG, review status, **Publish** |
| **Assignments** | Main Admin, Sub-Admin | Assign published courses by `member`, `group`, or `category` with mandatory flag |
| **Reports** | All org admins | View explainable **Risk Signals** (`multiple_ips`, `tab_switching`, etc.) & **Export CSV** |
| **Access Tokens** | **Main Admin only** | Create Platform Admin access tokens with **Expiry Date picker** (`<input type="date" />`, default +7 days, `min={today}`, resolves to `23:59:59+00:00`), one-time copyable token display (stored SHA-256 hashed), expiry/revoked status, instant **Revoke** |
| **Audit Logs** | Main Admin, Sub-Admin | Chronological org-scoped audit trail (`source="copilot"` flagged separately, zero raw tokens/secrets) |

### 5.4 Slide-Over AI Copilot Drawer (`OrgAdminConsole.tsx`)
- Always accessible via **Open Copilot** button in the hero banner.
- Calls `orgApi.copilotChat(message, confirmAction?)`.
- Reads full live dashboard state + org-isolated RAG excerpts; renders responses via `MarkdownLesson`.
- **Action execution:** Can create groups, add members, issue invitations, publish/assign courses, and (for Main Admin only) create access tokens — automatically calls `invalidateAllOrgData()` so tables update live.
- **Safety gates:** Destructive actions (`remove_member`, `revoke_token`, `revoke_invitation`) render inline **Confirm Action / Cancel** buttons and only execute after explicit user click. Non-main-admin `create_token` requests are deterministically blocked.

---

## 6. Public One-Time Onboarding & Join Flows

- **`/setup/org/:token` (`OrgSetupPage.tsx`):** On mount calls `orgApi.inspectOnboarding(token)`. Rejects invalid, expired, or already-used tokens. Valid form collects Full Name, Work Email, Admin Username, Password (min 6 chars) → calls `orgApi.completeOnboarding` → redirects to `/admin` after 1.8s.
- **`/join/:token` (`OrgJoinPage.tsx`):** On mount calls `orgApi.inspectInvite(token)`. Rejects invalid, revoked, or expired links. Valid form collects Full Name, Email, Department/Cohort, Username, Password → calls `orgApi.registerViaInvite` → redirects to `/login` after 1.8s.

---

## 7. API Client & State Isolation

| File | Key Responsibilities |
|---|---|
| `src/api/client.ts` | Base prefix `/api/v1/jinvexa`, injects learner `Authorization: Bearer` header, provides `withTokenQuery(url)` for `<img>` cover photos & `<audio>` lesson streams |
| `src/api/endpoints.ts` | Typed functions for `authApi`, `profileApi`, `discoveryApi`, `coursesApi`, `mentoringApi`, `assignmentsApi`, `healthApi`, and `adminApi` |
| `src/api/orgEndpoints.ts` | Dedicated `orgRequest()` targeting `/api/v2/org` with explicit token selector (`"admin"` / `"learner"` / `"none"`) so learner and admin sessions never collide |
| `src/stores/authStore.ts` | Persisted learner JWT + `user` object |
| `src/stores/adminAuthStore.ts` | Persisted admin JWT + `{ username, role, org_id, org_name }` |
| `src/stores/audioStore.ts` | Persisted `completedLessons` map (`Record<sessionId, lessonIndex[]>`) and active audio lesson track |

---

## 8. Build, Deployment & Verification
- **Docker build:** `docker compose up -d --build --no-deps jinvexa` runs `tsc -b && vite build` inside `node:22-alpine` and serves the compiled static bundle via `nginx:1.27-alpine` on `http://localhost:3000`.
- **Nginx proxy:** Routes `/api/v1/...` and `/api/v2/...` to `http://app:8000` (so `jinvexa` is the **only** host-exposed container port) and falls back SPA paths to `index.html`.
- **Verified E2E:** Latest live suite passed **`82 / 82`** assertions (`task-3396`) plus visual screenshot inspection across Learner Login, Admin Login, Learner Dashboard, Candidate Detailed Report Modal, and Upgraded Platform Admin Organisations Registry.
