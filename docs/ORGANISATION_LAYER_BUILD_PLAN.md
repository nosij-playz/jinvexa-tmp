# Jinvexa — Organisation / Enterprise Learning Layer Build Plan

> **Core Entrypoint Rule (Unified Login Architecture):**
> - **ALL Learners** *(personal users + org students, employees, staff, trainees, contractors)* sign in through the **single Learner Login (`/login`)**.
> - **ALL Admins** *(Platform Admin, Organisation Main Admin, Organisation Sub Admin)* sign in through the **single unified Admin Panel (`/admin`)**.
> - No separate `/org/login` or `/org/admin` login screens — the backend resolves each user's role, `org_id`, and `scope` from the signed JWT and renders the exact workspace automatically.

---

## 1. Unified Auth, Routing & RBAC Model

### 1.1 Learner Entrypoint (`/login` → `/`)
| Learner Type | Login | JWT Claims | What They See |
|---|---|---|---|
| Personal Learner | `/login` | `role: "learner"`, `org_id: null` | Personal AI courses + Free-to-Start catalog *(unchanged)* |
| Organisation Learner / Candidate | `/login` | `role: "learner"`, `org_id: "<org>"`, `category`, `group_ids[]`, `unit_ids[]` | Assigned org courses/training (with org badge & due dates) + permitted personal flows |

### 1.2 Unified Admin Panel (`/admin`)
| Admin Role | Login | JWT Claims | Workspace Shown Inside `/admin` |
|---|---|---|---|
| **Platform Admin** (`jinvexa-admin`) | `/admin` | `role: "platform_admin"`, `org_id: null` | **Platform Workspace:** Curated Courses & Quality Center, Organisations Registry *(aggregate counts only)*, Onboarding URL issuer, Token-Gated Org Detail Unlock |
| **Organisation Main Admin** | `/admin` | `role: "org_main_admin"`, `org_id: "<org>"`, `scope: "all"` | **Organisation Workspace:** Org Profile, People & CSV Import, Groups & Registration Forms, Sub-Admins, Org Documents, Course/Training Generator, Course Assignments, Engagement & Risk Reports, Platform Access Token Keys, Audit Log, AI Copilot |
| **Organisation Sub Admin** | `/admin` | `role: "org_sub_admin"`, `org_id: "<org>"`, `scope: { unit_ids[], group_ids[] }` | **Scoped Sub-Admin Workspace:** Same `/admin` shell with only delegated groups/units, candidates under their scope, scoped reports, and scope-locked AI Copilot |
| *(Optional)* Org Viewer | `/admin` | `role: "org_viewer"`, `org_id: "<org>"`, `readonly: true` | Read-only reports & aggregate org usage |

### 1.3 Special One-Time Public Setup Links (No Extra Login Portals)
- **`/setup/org/:onboardingToken`** — Org Main Admin sets username/password via Platform Admin's expiring link, then signs in at **`/admin`**.
- **`/join/:inviteToken`** — Candidate self-registers into an org group via a shareable link/form, then signs in at **`/login`**.

---

## 2. Container-by-Container Architecture (Additive to Existing 9 Containers)

All new org features sit behind `ORG_LAYER_ENABLED=true` and use **`/api/v2/org/...`** while keeping every existing **`/api/v1/jinvexa/...`** route unchanged.

| Container | New / Extended Components |
|---|---|
| **`db`** *(PostgreSQL)* | **New tables:** `organisations`, `org_units`, `org_memberships`, `org_groups`, `org_group_members`, `org_invitations`, `org_documents`, `org_course_assignments`, `learning_events`, `org_access_tokens`, `audit_logs`. **Nullable additive columns:** `org_id`, `course_type`, `audience_type` on existing `sessions` / `curated_courses`; `org_id` + `role` on `users`. |
| **`FILES`** | Isolated org storage path: `/data/jinvexa/orgs/{org_id}/docs/...` |
| **`Vectors`** *(`fastembed` + Postgres)* | Add nullable `org_id`, `doc_version`, `course_type`, `audience_type` on `doc_chunks`. **Strict tenant filter:** `WHERE org_id = %s` for org RAG, `WHERE org_id IS NULL` for personal RAG — zero cross-org retrieval. |
| **`Connectors`** | `Connectors/jinvexa/org_store.py` (scoped CRUD), `csv_importer.py` (validation + row error report), `event_store.py` (telemetry writes), `token_store.py` (SHA-256 hashed, expiring, revocable tokens), `audit_store.py` (append-only audit logs). |
| **`Agents`** | Two pipeline variants inside `TeachingAgent` / `LearningDiscoveryAgent`: **`course` pipeline** (outcomes, prerequisites, modules, reading list) and **`training` pipeline** (skill objectives, practical exercises, safety/compliance notes). Plus **Org Admin AI Copilot** whose tool calls execute the exact same `/api/v2/org/*` endpoints as the manual UI (with confirmation before destructive actions). |
| **`Graphs`** *(Airflow)* | Extend/add DAGs for: daily expiry of `org_access_tokens`, `org_invitations`, and `org_course_assignments`; automated risk-signal & learning-gap report aggregation; org-scoped doc quality & course safety audits. |
| **`App`** *(FastAPI)* | Unified `POST /api/v1/jinvexa/admin/login` authenticates **all three admin roles** (`platform_admin`, `org_main_admin`, `org_sub_admin`) and returns role + `org_id` + `scope` in JWT. Unified `POST /api/v1/jinvexa/auth/login` authenticates **all learners** (personal + org). New versioned router **`/api/v2/org/...`** enforces RBAC, `org_id`, sub-admin scope, and **token-gated Platform Admin org detail access**. |
| **`Jinvexa`** *(React Web UI)* | `/login` unchanged visually — automatically shows assigned org courses after login for org learners. `/admin` becomes the **single role-aware Admin Console** switching sidebar/tabs based on JWT role (`platform_admin`, `org_main_admin`, `org_sub_admin`). Add `/setup/org/:token` and `/join/:token` forms. |

---

## 3. End-to-End Security & Backward-Compatibility Guarantees

1. **Zero Cross-Tenant Leakage:** `org_id` and sub-admin `scope` are ALWAYS read from the verified JWT server-side — never trusted from client request bodies.
2. **Token-Gated Platform Admin Access:**
   - Default Platform Admin view returns **aggregate counts only** (sub-admins, learners, course/training counts, active/inactive usage, non-org personal user count).
   - Detailed org data returns **`403`** even for `platform_admin` unless a valid, unexpired, unrevoked `X-Org-Access-Token` issued by that org's Main Admin is supplied.
   - Tokens are stored SHA-256 hashed, revocable anytime, auto-expired by Airflow, and logged on every access in `audit_logs`.
3. **Explainable Risk Signals:** Multiple concurrent sessions, unusual device/IP shifts, tab-blur events, and abnormal attempt patterns are surfaced strictly as **risk signals** with evidence — never automatic cheating verdicts.
4. **Chatbot = Manual UI Parity:** Every AI Copilot tool calls the exact same `/api/v2/org/...` service API as the manual UI, enforces identical RBAC/scope checks, requires confirmation for destructive actions, and writes to `audit_logs`.
5. **100% Personal-User Compatibility:** Existing `/api/v1/jinvexa/*` APIs, personal RAG (`org_id IS NULL`), and existing learner dashboards continue working unchanged.

---

## 4. Phased Delivery Plan

| Phase | Scope | Key Deliverable |
|---|---|---|
| **Phase 1** | DB schema (additive, nullable `org_id`), unified admin login (`platform_admin` / `org_main_admin` / `org_sub_admin`), org provisioning, expiring onboarding URL (`/setup/org/:token`), Platform Admin aggregate counts | Platform Admin creates org → issues onboarding link → Main Admin sets up credentials → logs in at `/admin` |
| **Phase 2** | People CRUD, CSV bulk import with error report, Groups, configurable registration forms (`/join/:inviteToken`), invitation expiry/revoke, scoped Sub-Admins | Org Main Admin adds members, creates groups & sub-admins; sub-admins sign in at `/admin` and see only their scope |
| **Phase 3** | Org-scoped `FILES` storage, `Vectors` `org_id` namespace isolation, doc versioning & citations, **`course` vs `training` generation pipelines**, review/approve/publish gate | Org Admin uploads docs and generates cited courses or training programmes with zero cross-org leakage |
| **Phase 4** | Course/training assignments (individual, group, category, unit) with start/end dates & mandatory flags; learner dashboard shows assigned org courses | Org learners sign in at `/login` and access only their assigned org content |
| **Phase 5** | `learning_events` tracking, engagement & time-on-task analytics, strengths/weaknesses/gaps, explainable **risk signals**, CSV/JSON export | Org Admin & Sub-Admin view scoped analytics and explainable risk reports |
| **Phase 6** | Time-bound, scoped, hashed, revocable **Org Access Token Keys**; Platform Admin token-gated detail view; Airflow daily expiry DAG; full `audit_logs` | Platform Admin unlocks org detail only with an active Main-Admin-issued token |
| **Phase 7** | **Permission-aware Admin AI Copilot** inside `/admin` with tool calls mirroring manual UI APIs, confirmation prompts, and audit logging | All admin roles perform permitted tasks via chat or manual UI with identical behavior |
| **Phase 8** | *(Optional Hardening)* Org branding, notifications/SMTP email templates, org quotas/limits, data retention policies, SSO/SAML | Production enterprise readiness |

---

## 5. Open Decisions to Confirm Before Starting Phase 1

1. **Platform Admin org list without token:** Show **org name + domain + aggregate counts**, or strictly anonymized counts?
2. **Org Token scopes:** Granular scopes (`read:reports`, `read:members`, `read:courses`) or single `read:all` for v1?
3. **Onboarding & Invite links:** Copyable shareable URLs in the UI for v1 *(no SMTP setup needed yet)*, adding email delivery in Phase 8?
4. **Execution start:** Proceed with **Phase 1 end-to-end** (DB + unified `/admin` & `/login` auth + `/setup/org/:token` + Platform Admin counts + live tests)?
