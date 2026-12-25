# Jinvexa — Final 100% End-to-End Execution Plan

**Owner:** `@VibrantVinay`  
**Active Developer Branch:** `jinvexa-vinayc` (in both `ECHELONTECH-ORGANISATION/PLATFORM-img` and `ECHELONTECH-ORGANISATION/Jinvexa`)  
**Baseline (Merged):**
- `PLATFORM-img#1` merged into `jinvexa` (ARQ + Redis running inside `app`, low-priority `connectors` video rendering with `MEDIA_CONCURRENCY=1`, pooled `httpx`, DB `ThreadedConnectionPool` + ping, Redis login rate limit, `64 KB` streaming media, `250`-row CSV `execute_values`, `markdown_to_speech` + `word_cues`, `code`/`recap` templates, `poster.png`, CI with `ffmpeg`)
- `Jinvexa#1` merged into `main` (`AdminShell`, `React.lazy` + exact `manualChunks`, `generatingJobIds` race fix, Nginx security headers + CSP, `og:image`, CI bundle budget, live `/api/health` footer, form a11y labels)

**Objective:** Close **100% of every remaining gap** across all 5 `docs/pending/` specifications with **zero blockers, zero regressions, and verifiable acceptance gates** in clean, focused follow-up PRs.

> **Branch & Merge Rule:** Always pull latest `jinvexa` (`PLATFORM-img`) / `main` (`Jinvexa`) into `jinvexa-vinayc` before starting each phase. Ship **Platform PR first, then UI PR** whenever an API contract changes. Never push secrets, `.env`, or Vault files.

---

## PR Sequence Overview

| Next PR | Phase | Repo(s) | Goal |
|---|---|---|---|
| **PR #2** | **Phase 1** — True Studio A/V Sync Engine | `PLATFORM-img` | Eliminate A/V drift forever (per-scene TTS + `TimedScene` + spoken anchors + `Inter`/`JetBrains Mono` + cross-fades + active-word captions) |
| **PR #3** | **Phase 2** — Live Per-Lesson Progress & Perf Finish | `PLATFORM-img` + `Jinvexa` | Real per-lesson progress bar, Redis RL reconnect cooldown, `pgvector` HNSW index, `X-Accel-Redirect`/range streaming, `/tmp` TTL cleanup, LLM response cache |
| **PR #4** | **Phase 3** — Complete SaaS Admin & Org UI Shell | `Jinvexa` | Decompose `AdminShell`, full Platform Admin sidebar, Org modals/drawers, sticky tables + `⋯` menus + bulk bar, `Reports` full tables, `⌘K` entity search, notification bell, account menu, virtualization & debouncing |
| **PR #5** | **Phase 4** — Auth Lifecycle, Email & Security Hardening | `PLATFORM-img` + `Jinvexa` | Transactional email provider, password reset, email verification, refresh token rotation, optional TOTP MFA, deterministic Ask AI fallbacks (`BOT-002`) |
| **PR #6** | **Phase 5** — Production Ops, DB Migrations, Backups & Observability | `PLATFORM-img` + `Jinvexa` | Alembic migrations, daily encrypted Postgres/`FILES` backups + restore script, HTTPS/TLS prod Compose + HSTS, Sentry + structured JSON logs + metrics, Playwright E2E CI |
| **PR #7** | **Phase 6** — Enterprise Monetization, SSO & Compliance | `PLATFORM-img` + `Jinvexa` | Stripe billing & metering, Google/Microsoft OIDC SSO + SAML 2.0 foundation, GDPR export/delete, legal pages (ToS/Privacy/DPA), WCAG 2.1 AA audit, Help Center |

---

## Phase 1 — True Studio A/V Sync Engine (PR #2 — `PLATFORM-img`)

**Closes 100% of:** `AUDIO_VIDEO_SYNC_FIX_PLAN.md`

### Deliverables
1. **Bundle brand fonts in `Connectors/Dockerfile`:**
   - Install/copy `Inter` (`Regular`, `Medium`, `SemiBold`, `Bold`) and `JetBrains Mono` into `/usr/share/fonts/`.
   - Verify `_font()` resolves `Inter` & `JetBrains Mono` inside the running `connectors` container.
2. **Structured Storyboard (`PlannedScene` + validator) in `Connectors/jinvexa/video_generator.py`:**
   - Single source of truth driving **TTS narration, exact scene bounds, visual cards/data/code, highlight cues, and captions**.
   - Validate max card word counts so text never overflows or clips.
   - Support all templates: `title` (opening hook with instructor badge *Andrew*/*Ava*), `flow`, `network`, `compare`, `chart` (**real lesson numbers only**), `code` (syntax-highlighted light IDE card), `concept`, and `recap`.
3. **Per-scene TTS + `TimedScene` Timeline (NO monolithic MP3 stretching!):**
   - Synthesize each scene individually via `tts_engine.synthesize_with_timings(scene.spoken_text, gender, scene_mp3)` → exact `(scene_mp3, word_cues)`.
   - Measure exact `speech_duration_s = probe_audio_duration(scene_mp3)`.
   - Set `lead_in_s = 0.45`, `settle_s = 0.75`, `scene_total_s = lead_in_s + speech_duration_s + settle_s`.
   - Pad each scene with `adelay=450|450,apad=pad_dur=0.75,afade=t=in:st=0:d=0.02,loudnorm=I=-16:TP=-1.5:LRA=11` and normalize to `-ar 24000 -ac 1 -c:a libmp3lame -b:a 96k`.
   - Concatenate cleanly with `ffmpeg -f concat -safe 0 -c copy`.
   - **180s floor rule:** Scenes `0..N-1` are **never** stretched. Append a closing spoken **`recap`** scene to absorb any remaining duration to reach `180.0s` (with optional soft `-26 dB` chime fade on intro/outro).
4. **Spoken-Anchor Animations, Cross-Fades & Real RMS Waveform:**
   - Compute `bullet_start_s[k]` from the exact matching `WordCue.start_s` inside each scene.
   - Compute `rms_envelope` (per `0.1s` slice) from mastered audio so the header speaking waveform moves strictly with real speech and rests flat during pauses.
   - Add **`0.35s` smooth alpha cross-fade transitions** between consecutive scenes.
   - Highlight the **currently spoken word** in Cobalt (`#0056D2`) inside the floating white subtitle bar (1:1 parity with `captions.srt` and `captions.vtt`).
5. **Deterministic Content-Hash Scene Cache & CFR Final Mux:**
   - Cache each rendered scene clip & MP3 by `sha256(scene_json + voice + theme_version)`.
   - Track cumulative `target_end_frame = round(global_end_s * RENDER_FPS)` (`±1 frame` max drift).
   - Final mux: `-vsync cfr -r 24 -c:v libx264 -profile:v high -level 4.0 -pix_fmt yuv420p -preset veryfast -crf 21 -af "aresample=async=1:first_pts=0" -c:a aac -b:a 128k -c:s mov_text -movflags +faststart`.
   - Automated post-render QA check (`ffprobe` parity, `astats` peak `< -1.0 dBFS`, no unintended mid-video silence `> 2.5s`, non-empty `poster.png`).

### Acceptance Gate (PR #2)
- [ ] Unit test with **uneven scene lengths** (e.g., `2s`, `18s`, `4s`, `22s`, `6s`) proves every scene video start matches audio start within **`±0.08s`**.
- [ ] `captions.vtt` first/last cue matches actual speech onset/offset within **`±0.25s`**.
- [ ] `abs(video_duration - audio_duration) <= 0.25s` and `video_duration >= 180.0s`.
- [ ] Full 3-minute sample MP4 generated, visually checked at `0:15`, `0:45`, `1:30`, `2:15`, `2:45` in Chrome & VLC (zero drift).
- [ ] CI `python` + `compose` green (with `ffmpeg` installed).

---

## Phase 2 — Live Per-Lesson Progress & Remaining Perf Items (PR #3 — `PLATFORM-img` + `Jinvexa`)

**Closes 100% of:** `SYSTEM_PERFORMANCE_OPTIMIZATION_PLAN.md`

### Backend (`PLATFORM-img`)
1. **Per-lesson live progress (`Agents/jinvexa/TeachingAgent.py` + `App/jinvexa/course_worker.py`):**
   - Publish progress to Redis `course-generation:{session_id}` after each lesson (`completed_lessons`, `total_lessons`, `current_lesson`, `stage`, `eta_seconds`).
2. **Redis Rate-Limiter Reconnect Cooldown (`App/jinvexa/security.py`):**
   - Replace permanent `_redis_rl_init_done = True` latch with retry-after-cooldown (`30s`) so a transient Redis restart self-heals automatically.
3. **`pgvector` HNSW Index (`Vectors/`):**
   - Add additive `CREATE INDEX IF NOT EXISTS ... USING hnsw (embedding vector_cosine_ops)` filtered strictly by `org_id` namespace first.
4. **LLM Response Cache & Interactive Failover Timeout (`Agents/jinvexa/router.py`):**
   - Shorten interactive failover timeout (e.g. `12–15s` for Ask AI / discovery chat) and add Redis/TTL cache for deterministic repeatable prompts keyed by `sha256(org_id + model + prompt)`.
5. **Media Streaming & Temp Cleanup:**
   - Ensure `Files/files_service.py` returns native `206 Partial Content` on `Range` headers (or offload via Nginx `X-Accel-Redirect`).
   - Add scheduled TTL cleanup for `/tmp/jinvexa_*` scratch files inside `connectors` and `agents`.
6. **Nginx Upstream Keepalive (`Jinvexa/nginx.conf`):**
   - Add keepalive upstream tuning where compatible with Docker DNS resolution.

### Frontend (`Jinvexa`)
- Display live per-lesson progress bar & stage label (`Lesson 3 of 6 — Rendering video…`) in `CourseOverviewPage.tsx`.
- Complete live Chrome visual pass on `formatCourseDuration` and removed weeks dropdown.

### Acceptance Gate (PR #3)
- [ ] `POST /courses/{id}/generate` shows smooth live lesson-by-lesson progress across reloads.
- [ ] `/courses` & `/catalog` p95 **`< 150ms`** with `50+` courses.
- [ ] `1,000`-row `large_people.csv` import finishes cleanly in **`< 5s`**.
- [ ] Concurrent `video` + `audio` course generation produces **`0`** TTS timeouts or downgrades.
- [ ] Redis restart during login testing auto-reconnects within `30s` without restarting `app`.

---

## Phase 3 — Complete SaaS Admin & Org UI Shell (PR #4 — `Jinvexa`)

**Closes 100% of:** `ADMIN_ORG_UI_ENHANCEMENT_PLAN.md`

### Deliverables
1. **Decompose `AdminShell.tsx` into clean reusable primitives (`src/components/layout/`):**
   - `AdminShell.tsx`, `AdminSidebar.tsx`, `AdminTopbar.tsx`, `AdminFooter.tsx`, `CommandPalette.tsx`, `AdminPageHeader.tsx`.
2. **Complete Topbar, Sidebar & Utility Footer:**
   - Topbar: **Notification bell popover** (overdue assignments, pending invites, failed docs, quota `≥ 80%`) + **Account dropdown menu** (profile, role badge, keyboard shortcuts `?`, sign out).
   - Sidebar: **workspace identity card + compact quota mini-bar** (Cobalt `<70%`, Amber `70–89%`, Red `≥90%`) + count badges (`tabular-nums`).
   - Footer: real `/api/health` dot + **Help/Docs, Support, Privacy, Terms** links.
3. **Platform Admin Full Sidebar (`AdminPage.tsx`):**
   - Add `Overview`, `Governance & Tokens`, `Audit Logs`, and `System Status` (business-friendly labels only — zero internal tech names).
4. **Org Admin Polish (`OrgAdminConsole.tsx`):**
   - Move inline create forms (`Groups`, `Documents`, `Courses`, `Tokens`) into clean Modals/Drawers triggered from `AdminPageHeader`.
   - Upgrade `Reports` to full `Progress`, `Time Spent`, `Knowledge Gaps`, and `Risk Signals` tables with CSV export and explainability drawer.
   - Add **sticky table headers**, row **overflow menus (`⋯`)**, **multi-select bulk action bar**, **debounced (`250ms`) search inputs**, and **table virtualization** when rows `> 100`.
   - Upgrade `CommandPalette` (`⌘K`) to search **entities** (orgs, people, groups, courses) + quick actions (*Add Member*, *Create Group*, *Create Token*, *Ask AI*).
5. **Tighten UI CI bundle budget:**
   - Enforce initial chunk `< 250 KB` gzip in `.github/workflows/ui-ci.yml`.
   - Convert `og:image` / `twitter:image` to configurable absolute URL via Vite env var for production deploys.

### Acceptance Gate (PR #4)
- [ ] Zero missing `<label>`/`id`/`name` console warnings across `/admin` and Org Console.
- [ ] Responsive verified at `1440px`, `1024px`, and `390px`.
- [ ] All async tables implement `Skeleton`, `EmptyState`, `ErrorState` (with Retry), and populated state.
- [ ] Keyboard navigation (`⌘K`, `ESC`, `[`, Arrow keys, Tab focus traps) verified.
- [ ] Initial JS chunk `< 250 KB` gzip; `npm run build` exits `0`.

---

## Phase 4 — Auth Lifecycle, Transactional Email & Ask AI Determinism (PR #5 — `PLATFORM-img` + `Jinvexa`)

**Closes P0 Auth/Email + P1 LLM Determinism in:** `PRODUCTION_SAAS_READINESS_PLAN.md`

### Deliverables
1. **Transactional `NotificationService` (`App/jinvexa/notifications.py`):**
   - Pluggable provider adapter (Resend / Postmark / AWS SES) with retry queue & delivery logging (`sent`, `bounced`, `failed`).
   - Branded HTML + plain-text templates: Org Onboarding, Member Invite, Group Form Confirmation, Deadline Reminder, Course Completion, Password Reset, Email Verification.
2. **Complete Auth Lifecycle:**
   - Forgot / Reset password (single-use, time-limited hashed token) + Email verification on self-signup.
   - Short-lived access JWTs (`15–30 min`) + rotating HttpOnly refresh tokens + **Log out of all devices**.
   - Optional TOTP 2FA/MFA for Platform Admins and Org Main Admins.
3. **Deterministic Ask AI Guardrails:**
   - Add deterministic intent fallbacks for all core Org Admin copilot actions (`create_group`, `list_members`, `assign_course`, `view_risks`, `revoke_token`) so happy-path tool calls never flake (`BOT-002` permanently green).

### Acceptance Gate (PR #5)
- [ ] Password reset & email verification tested end-to-end (expired/reused tokens rejected with `400`).
- [ ] Refresh token rotation revokes old token and blocks reuse; logout-all invalidates active sessions.
- [ ] Email delivery logs recorded in audit history with automatic retry on transient failure.
- [ ] Ask AI test suite (`BOT-001..005` + `SUB-012`) passes **100% deterministically** across 5 consecutive runs.

---

## Phase 5 — Production Ops, Migrations, Backups & Observability (PR #6 — `PLATFORM-img` + `Jinvexa`)

**Closes P0 Infra + P2 CI/Observability in:** `PRODUCTION_SAAS_READINESS_PLAN.md`

### Deliverables
1. **Versioned DB Migrations (Alembic):**
   - Baseline current schema + org layer tables + composite/HNSW indexes into versioned migrations with verified `upgrade head` and `downgrade -1` rollback test.
2. **Production Compose & TLS:**
   - `docker-compose.prod.yml` with Caddy/Nginx TLS termination, HSTS, strict CORS allowlist, and Vault prod configuration (zero plaintext secrets).
3. **Automated Encrypted Backups + Restore Drill:**
   - Daily encrypted backup script for PostgreSQL (`pg_dump`) + `FILES` volume with retention rotation & documented tested restore command.
4. **Structured Logging, Sentry & Metrics:**
   - JSON logs carrying `request_id`, `org_id`, and `user_id` correlation.
   - Sentry SDK across Python services + React ErrorBoundary.
   - `/metrics` endpoint (Prometheus format): generation duration/failures, TTS/video fallback rate, LLM failovers, vector latency, login `401`/`403`/`429`.
5. **Automated Playwright E2E + Lint/Security CI:**
   - Add ESLint + Ruff + `pip-audit` + `npm audit` + secret scanning + Playwright smoke tests covering login, course overview, generation, classroom player, org console, and platform admin.

### Acceptance Gate (PR #6)
- [ ] Clean DB migration `upgrade head → downgrade → upgrade head` succeeds with zero data loss.
- [ ] Fresh restore from backup passes full smoke test.
- [ ] CI runs lint, unit tests, security audits, builds, and Playwright E2E smoke suite green.

---

## Phase 6 — Enterprise Monetization, SSO & Compliance (PR #7 — `PLATFORM-img` + `Jinvexa`)

**Closes remaining P1/P2 items in:** `PRODUCTION_SAAS_READINESS_PLAN.md`

### Deliverables
1. **Stripe Billing & Quota Metering:** Checkout, Customer Portal, webhooks (`invoice.paid`, `subscription.updated/deleted`), plan tiers mapped to Org quotas, trial expiry banner, invoice history, `80%`/`95%` quota email alerts.
2. **SSO / OIDC / SAML 2.0:** Google & Microsoft OIDC login + SAML 2.0 configuration UI for enterprise orgs.
3. **GDPR, Privacy & Legal:** Export My Data (JSON/ZIP), Delete My Account (Right to Erasure), PII redaction in logs, downloadable Audit Log exports (CSV/JSON), and published Terms of Service / Privacy Policy / Cookie Policy / DPA pages.
4. **LMS Depth & Growth:** Public verifiable certificate links + PDF certificate download, inline lesson notes/bookmarks, multi-org workspace switcher, Help Center/Docs, guided onboarding tour, and WCAG 2.1 AA Axe audit fixes.

### Final Go-Live Sign-Off Gate
```text
[ ] All 6 follow-up PRs merged and green on CI
[ ] Zero P0/P1 blockers remaining across all 5 docs/pending plans
[ ] Full Org Layer E2E suite (82/82+) + personal-user regression green
[ ] 3-minute studio video passes ±0.08s scene lock & ±0.25s caption sync QA gate
[ ] Concurrent video + audio generation causes 0 TTS timeouts or downgrades
[ ] HTTPS/TLS + backups + Sentry + uptime monitor active
[ ] Legal pages (ToS, Privacy, DPA) live and linked
[ ] 7-day pilot org soak clean with zero tenant-isolation or auth incidents
```
