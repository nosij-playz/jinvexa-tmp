# Jinvexa Organisation Layer — Feature Enhancement Status Matrix

| Section | Feature Area | Status | Evidence / Test IDs |
|---|---|---|---|
| 2 | Platform Admin & Org Onboarding | **Delivered** | `PA-001..003, 005..007, 009..014, 016, 017` |
| 3 | Organisation Main Admin Console | **Delivered** | `OADM-001, 003..005, 008..009` |
| 4 | People Management & CSV Import | **Delivered** | `PPL-001..002, 004, 006..007, 013..014` |
| 5 | Groups, Forms & Invitations | **Delivered** | `GRP-001..004, 007, 011` |
| 6 | Sub-Admin Delegation & RBAC/Scope | **Delivered** | `SUB-001, 005, 010, 012` |
| 7 | Document Upload & Vector Isolation | **Delivered** | `DOC-001, 007, 011`, `SEC-002` |
| 8 | Course & Training RAG Generation | **Delivered** | `RAG-001, 007, 010` |
| 9 | Course Access & Assignments | **Delivered** | `ASN-001..003` |
| 10 | Learner Experience | **Delivered** | `LRN-001, 010` |
| 11 | Monitoring & Engagement Events | **Delivered** | `MON-001..002` |
| 12 | Reports (Progress, Time, Gaps, Risk) | **Delivered** | `REP-001..005, 008..009` |
| 13 | Org Access Token & PA Gate | **Delivered** | `TOK-001..004, 006..007, 013` |
| 14 | Admin AI Copilot & Parity | **Delivered** | `BOT-001..003, 005, 012` |
| 15 | Notifications (Email/SMS) | **Delivered with limitation** | Manual copy-link in UI; SMTP/SMS provider deferred (`NOT-001..006`) |
| 16 | Audit Logs | **Delivered** | `AUD-001..003` |
| 17 | Tenant Isolation & Security | **Delivered** | `SEC-002, 004, 006` |
| 18 | Backward Compatibility / Regression | **Delivered** | `REG-001, 004..005, 008` (existing v1 contracts untouched) |
| 19 | Quotas, Branding & SSO | **Delivered with limitation** | `QTA-001, 002` enforced; SSO/SAML & storage byte-cap deferred (`QTA-003, 006..007`) |
| 20 | Privacy, Retention & Export | **Deferred (P2)** | Basic CSV export delivered; automated purge jobs scheduled next sprint |
| 21 | Performance / Load (1,000-row SLA) | **Deferred (P2)** | Scheduled for staging load test (`PERF-001..007`) |
| 22 | Accessibility / WCAG Audit | **Deferred (P2)** | Baseline contrast & labels applied; full audit next sprint (`ACC-001..004`) |
| 23 | API Contract & Integration | **Delivered** | `/api/v2/org/...` live & additive |
| 24 | Migration & Rollback | **Delivered** | `MIG-001, MIG-002` (`Db/jinvexa/rollback_org_layer.sql`) |
