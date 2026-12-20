# Jinvexa Organisation / Enterprise Learning Layer — Release Notes

**Baseline Tag:** `org-layer-e2e-passed` (`edbb11a`)  
**Release Date:** 2026-12-20  
**Feature Flag:** `ORG_LAYER_ENABLED` (default `true`; set `false` for instant zero-data-loss kill switch)

## Environment Fingerprint
| Component | Port / Exposure | Notes |
|---|---|---|
| `jinvexa` (Web UI) | `3000:80` (only host-exposed port) | React 19 + Vite + Tailwind |
| `app` (API Gateway) | `8000/tcp` (internal) | FastAPI `/api/v1/jinvexa` + `/api/v2/org` |
| `connectors` (Data & Auth) | `8002/tcp` (internal) | PostgreSQL ORM + quota & lifecycle enforcement |
| `agents` (AI Orchestrator) | `8001/tcp` (internal) | Multi-provider LLM failover |
| `vectors` (RAG Engine) | `8004/tcp` (internal) | `BAAI/bge-small-en-v1.5` (384-dim ONNX) strict `org_id` isolation |
| `graphs` (Scheduler) | `8080/tcp` (internal) | 6 active workflows (0 import errors) |
| `db` (PostgreSQL 17) | `5432/tcp` (internal) | 12 additive org tables + `doc_chunks` |
| `vault` (Secrets) | `8200/tcp` (internal) | Encrypted provider credentials |
| `FILES` (Asset Store) | `8003/tcp` (internal) | Audio lessons, cover images, documents |

## Roles & Permissions Matrix
| Action | Platform Admin | Org Main Admin | Org Sub-Admin | Org Viewer | Learner |
|---|---|---|---|---|---|
| Registry aggregate counts (`non_org_personal_users`, quotas) | Allow | Deny (403) | Deny (403) | Deny (403) | Deny (403) |
| Create / Suspend / Reactivate org | Allow | Deny (403) | Deny (403) | Deny (403) | Deny (403) |
| View org PII / detailed reports | Token Required (403 without) | Allow | Scoped Only | Read Only | Deny (403) |
| Create / Revoke org access tokens | Deny (403) | Allow | Deny (403) | Deny (403) | Deny (403) |
| Manage people, groups, invitations | Token Required | Allow | Scoped Only | Deny (403) | Deny (403) |
| Upload org docs & generate courses/training | Token Required | Allow | Per Scope | Deny (403) | Deny (403) |
| Admin AI Copilot (with tool calls) | N/A | Allow | Scoped + Blocked `create_token` | Read Only | Deny (403) |
| View own assigned courses & progress | N/A | N/A | N/A | N/A | Allow |

## New API Surface (`/api/v2/org/...`)
- **Public one-time flows:** `GET/POST /setup/{token}`, `GET/POST /join/{token}`
- **Platform Admin:** `GET /platform/summary`, `POST /platform/organisations`, `POST /platform/organisations/{org_id}/onboarding-link`, `POST /platform/organisations/{org_id}/status`, `GET /platform/organisations/{org_id}/details` (`X-Org-Access-Token` required)
- **Org Admin & People:** `GET /me`, `GET/POST /members`, `DELETE /members/{id}`, `POST /members/import-csv`, `GET/POST /units`, `GET/POST /groups`, `POST /groups/{id}/members`, `GET/POST /invitations`, `POST /invitations/{id}/revoke`
- **Docs, Courses & Assignments:** `GET/POST /documents`, `GET /courses`, `POST /courses/generate`, `POST /courses/{id}/publish`, `GET/POST /assignments`, `GET /my-assignments`
- **Monitoring, Reports, Tokens & Copilot:** `POST /events`, `GET /reports/overview`, `GET /reports/risk-signals`, `GET /reports/members/{id}`, `GET /reports/export`, `GET/POST /tokens`, `POST /tokens/{id}/revoke`, `GET /audit-logs`, `POST /copilot/chat`

## Bucket A Fixes Shipped in Close-Out
- **Org Lifecycle (`PA-013`, `PA-014`, `PA-015`):** Platform Admin can now `suspend`, `reactivate`, or mark an org `expired` via API & UI. Suspended/expired org members cannot log in (`401`) and active JWTs are immediately blocked (`403`).
- **Quota Hard-Blocks (`QTA-001`, `QTA-002`):** Enforced server-side `quota_users` and `quota_courses` limits (`403` with `QUOTA_USERS_EXCEEDED` / `QUOTA_COURSES_EXCEEDED`). Registry UI displays live quota progress bars.
- **Rollback Script (`MIG-002`):** Added [rollback_org_layer.sql](file:///d:/Jinvexa/Db/jinvexa/rollback_org_layer.sql) and documented zero-data-loss kill switch.

## Known Limitations (Bucket B — Deferred P1)
- **Automated Email/SMS (`NOT-001..006`):** No external SMTP/SMS provider wired; onboarding and invite URLs are copied and shared manually.
- **SSO/SAML (`QTA-006..007`):** Username/password unified login only (`/login` for learners, `/admin` for all admins).
- **Storage Quota Hard-Block (`QTA-003`):** User and course quotas enforced; storage quota byte-cap tracked for next sprint.

## Migration & Rollback (`MIG-002`)
1. **Forward migration:** Automatic additive `CREATE TABLE IF NOT EXISTS` in `Db/jinvexa/init.sql` and `Connectors/jinvexa/org_store.py`. Existing personal users retain `org_id IS NULL`.
2. **Safe rollback (recommended):** Set `ORG_LAYER_ENABLED=false`, restart `app`, and optionally revert container image tags. Additive tables stay inert with zero data loss.
3. **Destructive test-only teardown:** Run the commented block in `Db/jinvexa/rollback_org_layer.sql` only after taking a `pg_dump`.
