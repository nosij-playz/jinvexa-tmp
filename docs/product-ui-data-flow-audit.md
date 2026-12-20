# Jinvexa product and UI map

This document describes the product visible in the current source tree and records source, build, API and browser checks completed during the end-to-end review. It is an audit snapshot, not a claim that every workflow has been production certified.

## Product in one sentence

Jinvexa turns a learner's goal or source material into a tailored course, teaches it in a structured classroom with an AI mentor, then measures progress with assignments and certificates. Organisations can publish and assign shared learning, while platform administrators curate catalog material and manage organisations.

## Audience and jobs

| Audience | Main job | Primary workspace |
| --- | --- | --- |
| Independent learner | Learn a topic at an appropriate level and resume without losing context | My Learning, Discovery, Classroom, Mentor, Accomplishments |
| Organisation learner (employee or other assigned audience) | Complete required or recommended courses and demonstrate progress | Learner workspace and assigned course journey |
| Organisation viewer | Understand scoped participation, course and risk signals | Organisation reports and audit |
| Organisation sub-admin | Manage scoped learners, groups, assignments and content | Organisation console, constrained by scope and role |
| Organisation main admin | Set up the organisation and manage members, content, access and reporting | Full organisation console |
| Platform admin | Onboard organisations, curate shared catalog material and monitor quality workflows | Platform admin console |

## Learner journey and data flow

1. **Arrive and authenticate.** `/` is public landing; `/login` and `/register` call the FastAPI BFF. The browser stores learner token and basic identity in persisted Zustand state. Protected routes check token presence; each API call attaches a bearer token. A backend 401 clears local learner auth.
2. **Set context.** `/onboarding` and `/settings` collect profile preferences. The BFF delegates identity/profile and stats to Connectors.
3. **Create a learning path.** `/explore/new` submits a goal to Agents or uploads a source to Connectors/FILES, then starts reference discovery. Answers and follow-up messages go through the BFF to Agents. The resulting session, plan, graph and source metadata are persisted by the service layer.
4. **Generate and study.** My Learning reads courses/sessions; course overview reads curriculum and generation status. Generation goes to Agents. Classroom lesson Markdown and audio are served through the BFF from FILES; progress and mentor prompts are tied to the learner/session.
5. **Assess and recognize.** Assignments come from Agents/Connectors; submissions are evaluated and progress is saved. `/accomplishments` reads progress/certificate eligibility.
6. **Return.** Authenticated learner queries use React Query and the token is persisted locally. Sign out clears persisted auth and query cache.

```mermaid
flowchart LR
  L[Learner browser] --> UI[React SPA]
  UI -->|Bearer API requests| BFF[FastAPI BFF]
  BFF --> C[Connectors: auth, profiles, persistence, extraction]
  BFF --> A[Agents: discovery, course generation, mentor, evaluation]
  C --> DB[(PostgreSQL)]
  C --> F[FILES: uploads, lessons, audio]
  A --> V[Vault: provider secrets/config]
  A --> C
  UI -->|media via same origin| BFF
```

## Organisation and platform flows

- **Organisation setup/join:** invitation or setup token routes load `/setup/org/:token` and `/join/:token`; setup creates the main admin, join creates learner membership.
- **Organisation admin:** admin auth is persisted separately from learner auth. `adminAuthStore` carries a role (`org_main_admin`, `org_sub_admin`, `org_viewer`, platform roles) and optional organisation/scope metadata. `OrgAdminConsole` offers overview, people, groups, documents, courses, assignments, reports, tokens and audit. Its requests use `/org/*`; backend scope and role checks are authoritative. Many mutations write audit events.
- **Platform admin:** `/admin` selects login or console based on admin auth. Platform console covers curated source upload, quality checking, course generation, organisation management and DAG runs. Curated upload flows browser → BFF → FILES upload → Connectors extraction and PostgreSQL record → vector indexing → quality DAG; generation creates a shared session, asks Agents to generate, updates status and triggers quality/image DAGs.
- **Admin copilot:** organisation copilot reads scoped data and can return a pending action requiring explicit UI confirmation. Role checks and audit logging live in `org_router.py`.

## Route and screen inventory

| Route | Screen | Audience / access |
| --- | --- | --- |
| `/` | Landing page | Public; signed-in logo returns to My Learning |
| `/login` | Learner sign-in | Learners and organisation members |
| `/register` | Learner account creation | Public personal learner registration |
| `/dashboard` | My Learning | Signed-in learners; includes organisation assignments |
| `/explore/new` | Create learning path | Signed-in learners; goal or source based discovery |
| `/learn/:sessionId` | Course overview | Signed-in learners; syllabus, generation and assessment entry |
| `/learn/:sessionId/lesson/:lessonIndex` | Classroom player | Signed-in learners; lesson, audio and mentor |
| `/learn/:sessionId/assignment/:assignmentId` | Assessment | Signed-in learners; answer and feedback |
| `/mentor` | Mentor hub | Signed-in learners |
| `/accomplishments` | Accomplishments | Signed-in learners; progress/certificates |
| `/onboarding` | Learner profile setup | Signed-in learners |
| `/settings` | Learner settings | Signed-in learners |
| `/admin`, `/admin/login` | Admin login and role dispatcher | Platform admin, org main admin, sub-admin, viewer |
| `/setup/org/:token` | First organisation admin setup | One-time organisation setup link |
| `/join/:token` | Organisation member join | Invitation link |
| `*` | Redirect to `/` | Unknown path |

The authenticated organisation roles share `OrgAdminConsole`, with role checks controlling actions and main-admin-only tabs. The platform admin role has a separate console with curated catalogue and organisation management panels.

## UI conventions found

- React 19, TypeScript, React Router, TanStack Query, Zustand, Tailwind and Lucide.
- Shared shell has sticky top navigation, skip-to-content link, consistent cobalt actions, neutral cards and shared field/modal/table primitives.
- Lesson content uses Markdown styling; the classroom is intentionally full height. The UI includes reusable empty states, loading/error feedback, toast, drawer and confirmation components.
- User-facing navigation is route based. There is no general browser-history back control in the shell; course/classroom flows use explicit parent links. This is safer than assuming browser history exists, but pages entered via deep link need a clear destination.

## Audit findings and priorities

### Fixed in this pass

- Platform curated-course removal is now a reversible archive. The confirmation explains that source and search data remain available; Archived courses has a restore action. Archived entries are excluded from the active catalogue and restore to their prior status.
- CSV import displays the actual added/skipped counts. Organisation group, invitation, upload, generation, publication, assignment and report actions return clear success/error feedback.
- Organisation console copy now explains the role’s job and read-only access. Sub-admins can add learners and assign published courses within their group scope; main admins can select groups when creating learners or sub-admins. Viewer role no longer sees controls that its API role rejects. The backend validates sub-admin group scope for member creation and assignments, and member creation inserts the person into selected group rosters in the same database transaction so scoped views can find them.
- Member removal, invitation revocation and access-token revocation now require a clear confirmation with the effect explained. Organisation mutations use success/error toasts instead of reporting success silently or as an informational warning.

### Follow-up work required for end-to-end confidence

- **Production readiness:** role workflows and core learner screens were exercised locally, including main admin, scoped sub-admin, viewer, platform admin and a temporary organisation learner. This does not replace acceptance testing with real tenant data, supported browsers, production identity policy and a production deployment rehearsal.
- **Undo/rollback:** curated catalog items support archive/restore. Organisation member removal remains hard delete; invitation/token revocation and organisation suspension remain non-restorable or manually reversible and should be treated as separate policy decisions.
- **Change history:** organisation audit API and UI tab exist. Platform DAG runs show operational history. A user-facing changelog and restore/version history for courses or uploaded content were not found in the reviewed routes.
- **Navigation and recovery:** route access and primary back links were reviewed, including learner deep links and admin route dispatch. A complete form-by-form audit of unsaved-change warnings, modal focus/Escape behavior, refresh recovery and expired-session recovery remains outstanding.
- **Operational clarity:** asynchronous course generation and DAG checks should consistently show queued/running/completed/failed states, next action and retry path. Verify polling failure and duplicate-click handling in the live app.
- **Accessibility and responsive behavior:** source includes skip link and reduced-motion styling; test keyboard-only journeys, modal focus handling, labels/announcements, small-screen navigation and classroom panes in browser.
- **Security defaults:** the codebase contains fallback/demo credentials and a browser demo-account hint. Production deployment must replace/disable these and validate password reset, session expiry, rate limiting and secret rotation before being called production ready.
- **Assessment and AI journeys:** the learner lesson/mentor screens and API routes were inspected, but assessment submission/evaluation, goal-based course generation, uploads, certificate issuance and failure/retry cases were not all completed end-to-end in this pass.
- **Event reporting:** classroom now sends authenticated organisation `view`, visible study-time and completion events to the BFF. Browser-to-database event persistence and resulting report totals still need a dedicated live acceptance check; event delivery intentionally fails silently for personal learners and transient network errors.
- **Dashboard visualisations:** organisation dashboards now show role-scoped metric cards, activity count bars, course publication readiness and role-specific next actions. Platform dashboards show catalogue quality distribution, recent failed quality-run counts and organisation status distribution. These are count snapshots because the current API does not provide a time-series trend endpoint; no time trend is fabricated.
## Verification performed

- Mapped React routes, API client/auth stores, major learner and admin components, BFF endpoints and organisation route roles from source.
- Ran Python syntax compilation for the changed organisation BFF and connector modules; ran frontend TypeScript and Vite production builds successfully. Vite reports one bundle over 500 KB.
- Rebuilt and restarted the local UI container. `http://localhost:3000` returned 200 and `http://localhost:3000/api/health` returned 200 with Files, Connectors, Agents and Vectors reachable.
- Exercised local main-admin, sub-admin, viewer and platform-admin API/UI paths. Checked forbidden role actions and out-of-scope sub-admin operations, report scoping, member creation, learner sign-in and primary learner routes. These checks used temporary QA organisation data.
- Identified and fixed lesson metadata leaking into rendered Markdown, course/accomplishment return links targeting the landing route, and organisation report events missing from the learner classroom flow.
- Redesigned organisation and platform overview panels with role-aware KPI grids, clear count visualisations, course/quality readiness summaries and dashboard shortcuts.
- Ran `git diff --check` for the frontend repository with no whitespace errors.
