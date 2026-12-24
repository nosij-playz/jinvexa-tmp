# Jinvexa Production SaaS Readiness Plan

**Status:** Master Roadmap — Ready for Sprint Execution  
**Scope:** Full stack (`agents`, `app`, `connectors`, `vectors`, `graphs`, `db`, `FILES`, and `Jinvexa` Web UI)  
**Companion Doc:** [AUDIO_VIDEO_SYNC_FIX_PLAN.md](./AUDIO_VIDEO_SYNC_FIX_PLAN.md)  
**Goal:** Close every remaining gap between the current working product and a **production-grade, enterprise-ready, paying-customer SaaS platform**.

---

## 1. Executive Summary

Jinvexa’s core product architecture is already strong:
- Multi-tenant Organisations (`org_id` isolation, sub-admins, RBAC, token-gated platform admin access)
- RAG-grounded syllabus & course generation (`vectors` + Airflow/Graphs pipelines)
- Balanced `text` / `audio` / `video` courses with named voices (**Andrew** & **Ava**) and white/light animated chapter videos
- Linear/Stripe-inspired enterprise UI systemization

This plan organizes the remaining work into **4 tiers** and **3 focused sprints**, with explicit deliverables, acceptance criteria, and go-live gates.

---

## 2. Priority Matrix

| Tier | Theme | Target | Key Outcome |
|---|---|---|---|
| **P0** | Production Blockers | Before first paying customer | Reliable async jobs, isolated media, email, auth hardening, HTTPS & backups |
| **P1** | Enterprise SaaS Readiness | Colleges, SMEs & large orgs | Billing/Stripe, SSO/SAML, SLA-backed LLMs, GDPR/SOC 2, LMS depth |
| **P2** | Quality, Ops & Growth | Continuous maturity | CI/CD, observability, WCAG 2.1 AA, bundle splitting, docs & analytics |
| **Quick Wins** | Known Small Bugs | Sprint 1 Day 1 | Clean zero-papercut baseline |

---

## 3. Tier 1 — P0: Production Blockers

### 3.1 Transactional Email & Notifications
- **Gap:** No SMTP/provider configured; onboarding links, org invites, group forms, deadline reminders, and password resets are generated and copied manually.
- **Deliverables:**
  - Integrate provider (Resend / Postmark / AWS SES) behind an abstract `NotificationService`.
  - Branded HTML + plain-text templates: Org Onboarding, Member Invite, Group Form Confirmation, Deadline Reminder, Course Completion, Password Reset, Email Verification.
  - Retry queue + delivery status log (`sent`, `bounced`, `failed`) visible in Org Audit Logs.
- **Acceptance Criteria:** Inviting a member delivers a clickable email within `< 30s`, and failures are retried automatically and surfaced in logs.

### 3.2 Background Job Queue for Course Generation
- **Gap:** `POST /courses/{id}/generate` holds a long HTTP connection (`900s` proxy timeout) with `5s` polling.
- **Deliverables:**
  - Add Redis + ARQ (or Celery) job queue.
  - Change `POST /courses/{id}/generate` to return `202 Accepted` with `{ job_id, status: "queued" }`.
  - Stream/poll per-lesson live progress (`Lesson 3/6 — rendering video`, `eta_seconds`).
  - Support cancel, retry failed lesson, and automatic recovery on worker restart.
- **Acceptance Criteria:** Refreshing the browser, switching tabs, or closing the laptop never cancels or loses a running generation job; zero `504` timeouts.

### 3.3 Isolated Media Worker (Video & TTS Separation)
- **Gap:** Concurrent `ffmpeg` renders pegged `connectors` at **177% CPU**, causing `edge-tts` timeouts and degrading planned `audio` lessons to `text`.
- **Deliverables:**
  - Split rendering into a dedicated `media-worker` container with explicit concurrency cap (`1–2` concurrent renders) and CPU/memory limits.
  - Keep `connectors` lightweight for fast API, document parsing, and `edge-tts` requests.
  - Pair with the scene-locked pipeline in [AUDIO_VIDEO_SYNC_FIX_PLAN.md](./AUDIO_VIDEO_SYNC_FIX_PLAN.md).
- **Acceptance Criteria:** Running video generation simultaneously with `audio` lesson synthesis causes **zero** TTS timeouts or unwanted `audio → text` downgrades.

### 3.4 Auth Hardening & Account Lifecycle
- **Gap:** Missing password reset, email verification, refresh rotation, rate limiting, and admin MFA.
- **Deliverables:**
  - Forgot password / reset password flow (single-use, time-limited hashed tokens).
  - Email verification on self-signup.
  - Short-lived access JWTs (`15–30 min`) + rotating HttpOnly refresh tokens + *Log out of all devices*.
  - Brute-force protection / per-IP & per-account rate limiting on `/login` and `/admin/login`.
  - Optional TOTP 2FA/MFA for Platform Admins and Org Main Admins.
- **Acceptance Criteria:** Repeated invalid logins return `429 Too Many Requests`; stolen access tokens expire within `30 min`; revoking refresh tokens immediately logs out affected sessions.

### 3.5 Production Infrastructure & Security
- **Gap:** Currently HTTP on `localhost:3000`, dev Vault/.env secrets, no automated backups or versioned migration runner.
- **Deliverables:**
  - HTTPS/TLS termination (Caddy / Nginx / Cloudflare) with HSTS and strict security headers (`CSP`, `X-Frame-Options`, `X-Content-Type-Options`).
  - Production secrets management (Vault prod mode / cloud Secrets Manager) + strict CORS allowlist.
  - Automated daily encrypted backups for PostgreSQL + `FILES` storage with tested monthly restore drill.
  - Versioned DB migrations (Alembic) with CI check and tested rollback scripts.
- **Acceptance Criteria:** Zero plain HTTP endpoints in staging/prod; fresh restore from latest backup completes and passes smoke tests.

---

## 4. Tier 2 — P1: Enterprise SaaS Readiness

### 4.1 Billing, Subscriptions & Usage Metering
- Integrate Stripe Checkout + Customer Portal + webhooks (`invoice.paid`, `customer.subscription.updated/deleted`).
- Map tiers (Free / Starter / Team / Enterprise) directly onto existing Org quotas (seats, courses, storage, monthly generation credits).
- Add self-serve plan upgrades, trial expiry banners, invoice history, and `80%` / `95%` quota alert emails.

### 4.2 SSO / SAML 2.0 / OIDC & SCIM
- Add Google & Microsoft OIDC login for learners and SMEs.
- Add SAML 2.0 SSO for colleges and enterprise orgs.
- Add SCIM 2.0 directory sync (optional Phase 2) for automated onboarding/deprovisioning.

### 4.3 LLM Reliability, Cost Control & Tool-Calling Guarantees
- Configure SLA-backed primary/fallback model endpoints (avoid relying purely on free-tier limits in prod).
- Add per-org token/cost metering, daily budgets, and prompt/response caching for repeated queries.
- Add deterministic intent fallbacks for all core Org Admin **Ask AI** actions so happy-path tool calls never flake (closing the `BOT-002` variance).

### 4.4 Compliance, Privacy & Legal
- GDPR **Export My Data** (JSON/ZIP) and **Delete My Account / Right to Erasure** workflows.
- PII redaction filter for structured logs, error traces, and RAG chunks.
- Configurable org data-retention policies + downloadable Audit Log exports (CSV/JSON).
- Published legal pages: Terms of Service, Privacy Policy, Cookie Policy, and DPA template.

### 4.5 Product Depth & LMS Polish
- **Regenerate / Update Course** button on already-generated courses (`CourseOverviewPage.tsx`).
- Verifiable public certificate URLs + downloadable styled PDF certificates.
- Inline lesson notes, bookmarks, global course/lesson search, and spaced-repetition quizzes.
- Multi-org workspace switcher when one email belongs to multiple organisations.

---

## 5. Tier 3 — P2: Quality, Performance & Operations

### 5.1 Automated CI/CD & Testing Pipeline
- GitHub Actions workflow on every PR:
  - Frontend: `tsc -b`, ESLint, `vite build`, bundle-size budget check.
  - Backend: `pytest` / `unittest` suite (including `test_video_generator.py`), Ruff/lint.
  - Security: dependency audit (`pip-audit`, `npm audit`), secret scanning.
  - Staging deploy: Docker build + automated Playwright E2E smoke suite against critical flows.

### 5.2 Observability & Alerting
- Structured JSON logs with `request_id`, `org_id`, and `user_id` correlation.
- Sentry (or equivalent) error tracking across Python services and React UI.
- Metrics & dashboards (Prometheus/Grafana or cloud APM):
  - Course generation duration & failure rate
  - Video/TTS render latency & fallback rate
  - LLM failover rate & token cost per org
  - Vector query latency & tenant-isolation check telemetry
  - Login `401`/`403`/`429` spikes
- External uptime monitoring + public status page.

### 5.3 Accessibility (WCAG 2.1 AA)
- Fix missing `id` / `name` / `<label>` associations in `/admin` and `/org` forms.
- Verify full keyboard navigation, visible focus rings, and focus trapping in every Modal/Drawer/Classroom view.
- Run automated Axe/Lighthouse + screen-reader contrast audit (`>= 4.5:1` on text).

### 5.4 Frontend Performance & Scaling
- Split the single **`926 kB` (`271 kB` gzip)** JS bundle using route-level `React.lazy()` + `Suspense` (target initial chunk `< 250 kB` gzip).
- Add CDN + immutable cache headers for hashed JS/CSS assets and cached streaming headers for audio/video/images.
- Load-test `1,000`-row CSV member imports and concurrent learner classroom sessions.

### 5.5 Support & Growth Surfaces
- Public Help Center / Docs + quick-start guides for Org Admins.
- Guided in-app onboarding checklist / product tour for new learners and admins.
- In-app feedback & bug-report widget.
- SEO / Open Graph meta tags on `/` landing page + privacy-friendly funnel analytics (`Landing → Signup → First Course → Completion`).

---

## 6. Known Small Bugs (Fix First — Sprint 1 Day 1)

- [x] Fix transient **`401`** logged during learner sign-out (clear polling queries before dropping auth token).
- [x] Fix **Ask AI** markdown table displaying `username` instead of `full_name` in org member listings.
- [x] Migrate/relabel legacy pre-generated courses carrying old `Reading + Audio + Video` metadata tags (normalized on read in `App/jinvexa/router.py` based on stored media assets).
- [x] Add **Regenerate Course** action on already-generated courses in `CourseOverviewPage.tsx`.
- [ ] Complete live Chrome visual pass on the latest exact-duration display (`formatCourseDuration`) and removed weeks dropdown (requires running Docker stack).

---

## 7. Sprint Execution Plan

### Sprint 1 — Stability & Clean Baseline (Weeks 1–2)
- [ ] Clear all 5 items in Section 6 (Known Small Bugs).
- [ ] Implement isolated `media-worker` + Redis/ARQ background job queue for course generation & video rendering.
- [ ] Implement the audio–video sync & studio renderer upgrades from [AUDIO_VIDEO_SYNC_FIX_PLAN.md](./AUDIO_VIDEO_SYNC_FIX_PLAN.md).
- [ ] Set up GitHub Actions CI (`tsc`, lint, unit tests, Docker builds).

### Sprint 2 — Production Go-Live Foundation (Weeks 3–4)
- [ ] Integrate transactional email provider + core templates.
- [ ] Ship password reset, email verification, refresh token rotation, and login rate limiting.
- [ ] Configure HTTPS/TLS, production secrets, CORS, automated Postgres + `FILES` backups, and Alembic migrations.
- [ ] Add Sentry + structured JSON logging + core metrics dashboards.
- [ ] Ship route-level code splitting (`React.lazy`) to cut initial JS bundle size.

### Sprint 3 — Monetization, Enterprise & Compliance (Weeks 5–6)
- [ ] Integrate Stripe billing, webhooks, customer portal, and quota metering alerts.
- [ ] Ship Google/Microsoft OIDC SSO + SAML 2.0 foundation.
- [ ] Add GDPR export/delete flows, downloadable audit logs, and legal pages (ToS, Privacy, DPA).
- [ ] Run WCAG 2.1 AA accessibility audit, `1,000`-row CSV load test, and security pen-test checklist.
- [ ] Launch Help Center, Open Graph meta tags, and funnel analytics.

---

## 8. Production Go-Live Readiness Gate

Before flipping traffic to paying customers, every box below must be checked:

```text
[ ] Zero P0 items open
[ ] Automated CI green on main / jinvexa / jinvexa-vinayc
[ ] Course generation runs fully async with live per-lesson progress
[ ] Video & TTS run isolated with zero CPU-induced fallback errors
[ ] Audio, video, and captions pass ±0.08s / ±0.25s sync QA gate
[ ] Email delivery, password reset, and login rate limiting verified in staging
[ ] HTTPS/TLS + daily encrypted backups + tested restore verified
[ ] Sentry alerts & uptime monitor connected to on-call channel
[ ] Legal pages (ToS, Privacy Policy, DPA) live and linked from footer & signup
[ ] Pilot org 7-day soak clean with zero tenant-isolation or auth incidents
```
