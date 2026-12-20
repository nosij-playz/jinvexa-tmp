# Feature Enhancement Note: Organisation / Enterprise Learning Layer

## 1. Business Scenario

The existing AI-powered learning platform currently serves individual users and generates courses through a RAG-based syllabus pipeline. The proposed enhancement adds an **organisation layer** so colleges, schools, institutes, SMEs, and large companies can:

- Onboard as organisations.
- Invite and manage learners, staff, employees, students, groups, and sub-admins.
- Upload reference documents and generate **courses or training programmes** using the existing RAG architecture with organisation-specific pipelines.
- Restrict course access to selected audiences, groups, or organisation categories.
- Monitor learner engagement, completion, time spent, session behaviour, and learning gaps.
- Give organisation admins and sub-admins AI chatbots and manual UI controls for all operations.
- Allow the platform admin to see organisation usage counts and, only with a time-bound token shared by the organisation main admin, access detailed organisation information.

This must be delivered as an **additive enhancement**. Existing personal-user flows, course generation, RAG retrieval, authentication, and analytics must continue to work unchanged.

---

## 2. New Roles and Permission Model

| Role | Scope | Key Permissions |
|---|---|---|
| Platform Admin | Platform-wide | Add organisations, issue main-admin onboarding URL, view aggregate org usage counts, view non-org user counts, access org detail only with active org token |
| Organisation Main Admin | One organisation | Manage org profile, invite/add people, create groups/forms, create sub-admins, upload documents, generate courses/training, assign access, view reports, create/revoke token keys |
| Organisation Sub Admin | Assigned org unit/group/audience | Add/manage candidates under their scope, view reports for their scope, perform delegated tasks |
| Learner / Candidate | Own account | Access assigned courses/training, complete assessments, view own progress |
| Optional Org Viewer | One organisation | Read-only reports/usage if needed |

Permissions must be **RBAC + scope-based**: role plus organisation plus group/audience scope. Sub-admins must not see or modify candidates outside their delegated scope.

---

## 3. Feature Requirements

### 3.1 Organisation Onboarding and Provisioning

- Platform admin can create an organisation record: name, type, domain, contact, plan/quota, status.
- Platform admin generates a **main-admin onboarding URL/token** with expiry.
- Organisation main admin uses the URL to create credentials and complete organisation setup.
- Organisation status: invited, active, suspended, expired.
- Platform admin sees organisation registry and aggregate counts only:
  - Number of sub-admins.
  - Number of candidates/learners.
  - Course/training usage counts.
  - Active/inactive usage summary.
- Detailed organisation page/content requires an active **organisation access token** created by the main admin.

### 3.2 Organisation Admin Console

Organisation main admin can:

- Add/import people manually or via CSV.
- Assign roles and categories: student, employee, staff, trainee, contractor, custom category.
- Create groups and share group invitation links/forms.
- Create sub-admins and delegate scope.
- Upload reference documents for syllabus generation.
- Select course/training type and audience type/category.
- Generate, review, publish, and assign courses/training.
- Monitor learner progress and reports.
- Create/revoke organisation token keys for platform admin access.

Sub-admins can perform delegated tasks within their scope, including adding candidates under them and viewing scoped reports.

### 3.3 Groups, Forms, and Invitations

- Group creation with name, description, audience type, and members.
- Shareable invitation/form link for candidates to self-register into a group.
- Form fields configurable: name, email, employee/student ID, department, category, etc.
- Invitation expiry, resend, revoke, and status tracking.
- Bulk import with validation and error report.

### 3.4 Course and Training Generation with Existing RAG

Extend the existing RAG architecture; do not replace it.

Add organisation-scoped generation parameters:

- `organisation_id`
- `course_type`: `course` or `training`
- `audience_type` / `audience_category`
- `reference_documents[]`
- `target_role`, `duration`, `level`, `assessment_required`

Pipeline variants:

- **Course pipeline**: learning outcomes, prerequisites, modules, lessons, assessments, reading/reference list.
- **Training pipeline**: skill objectives, practical modules, duration, exercises, assessment, compliance/safety notes where applicable.

RAG requirements:

- Organisation-scoped vector namespaces and metadata filters: `org_id`, `doc_id`, `doc_version`, `course_type`, `audience_type`.
- No cross-organisation retrieval.
- Document ingestion: upload, parse, chunk, embed, version, and cite sources.
- Generated syllabus must show source citations where applicable.
- Approval/publish step before learners can access.
- Existing personal-user RAG path remains the default when no organisation context exists.

### 3.5 Course Access and Assignment

- Organisation admin assigns courses/training to:
  - Individual learners.
  - Groups.
  - Audience categories.
  - Organisation units/departments.
- Access rules support start/end dates, mandatory/optional, and completion deadlines.
- Learners see only assigned and permitted content.

### 3.6 Monitoring, Engagement, and Learning Reports

Track event-level data:

- Login sessions, session duration, active days.
- Course/training enrolment, start, progress, completion.
- Content views, lesson completion, assessment attempts and scores.
- Time-on-task and idle time where available.
- Device/session concurrency and abnormal session patterns.

Reports for organisation admin/sub-admin:

- Learner progress and completion status.
- Time spent vs expected.
- Attendance/engagement indicators.
- Strengths, weaknesses, and learning gaps based on assessments and activity.
- Risk indicators for suspected cheating or misuse: multiple concurrent sessions, unusual device/IP changes, abnormal answer patterns, tab/window switching where available, repeated attempts.

Important: cheating detection must be labelled as **risk signals**, not definitive proof. Reports must be explainable and auditable.

### 3.7 Platform Admin and Organisation Token Key

- Only the organisation main admin can create and share an organisation access token.
- Token must be:
  - Time-bound with expiry date.
  - Scoped to specific organisation and permitted actions.
  - Revocable at any time.
  - Stored hashed and audited.
- Platform admin can access organisation information/page only with a valid, active token.
- Token expiry must automatically block access.
- Platform admin default view remains aggregate usage counts and non-organisation user counts, not organisation content or PII.

### 3.8 Admin Chatbots with Manual UI Parity

All admin roles get a permission-aware chatbot that can:

- Answer questions about usage, learners, courses, reports, and gaps.
- Perform supported tasks through tool calls: invite users, create groups, upload docs, generate syllabus, assign courses, view reports, create/revoke tokens.
- Confirm before sensitive/destructive actions.
- Respect role and organisation scope.
- Log all chatbot actions to audit logs.

Every chatbot operation must also be available through the manual UI. Chatbot and UI must call the same service APIs to avoid divergent behaviour.

---

## 4. Additional Needed Enhancements

- Audit logs for all admin actions, chatbot actions, token usage, and data access.
- Notification system: invitations, course assignments, deadlines, report alerts.
- Org branding: logo, name, custom email templates.
- Quotas/limits per organisation: users, courses, storage, AI generation.
- Data retention and export policies.
- Consent and privacy controls for monitoring data.
- Optional SSO/SAML for large organisations.
- Accessibility and localisation support.
- Bulk export of reports.
- Support for organisation hierarchy/units/departments.

---

## 5. High-Level Architecture Changes

Add or extend entities:

- `Organisation`
- `OrgMembership`
- `OrgRole`
- `OrgGroup`
- `OrgUnit`
- `Invitation`
- `OrgDocument`
- `CourseTemplate`
- `Course`
- `Enrollment`
- `LearningEvent`
- `Progress`
- `AssessmentAttempt`
- `Report`
- `OrgAccessToken`
- `AuditLog`
- `ChatSession`

Existing tables should receive nullable `org_id` fields where needed. Existing personal users can have `org_id = null`.

New APIs should be versioned, e.g. `/api/v2/org/...`, while existing endpoints remain unchanged.

---

## 6. Backward Compatibility — Do Not Break Existing Things

This is a mandatory delivery condition:

- Existing personal-user signup, login, course generation, RAG retrieval, and reports must continue unchanged.
- Database changes must be additive and nullable; no destructive migrations.
- Existing RAG pipeline remains default when no organisation context is present.
- New organisation features must be feature-flagged.
- Existing APIs must not change contract; new org APIs are additive.
- Existing analytics and learner dashboards must not be affected.
- No cross-tenant data leakage: organisation data isolated by `org_id` and vector namespace.
- Platform admin access to org details must never bypass token requirement.
- Chatbot actions must not bypass permissions or audit logging.

---

## 7. Suggested Delivery Phases

1. Organisation model, roles, onboarding URL, main-admin setup, platform admin counts.
2. People/group/forms/invitations, sub-admin delegation.
3. Document upload and organisation-scoped RAG course/training pipelines.
4. Course assignment and access control.
5. Monitoring events, reports, risk signals, strengths/weaknesses/gaps.
6. Organisation token key and platform admin token-gated access.
7. Admin chatbots with tool calls and manual UI parity.
8. Hardening: audit, privacy, quotas, notifications, exports, SSO optional.

---

## 8. Acceptance Criteria

- Platform admin can create an organisation and issue a main-admin onboarding URL.
- Main admin can create credentials and add/sub-admin/manage people and groups.
- Organisation admin can upload documents and generate both course and training syllabi via RAG with org isolation.
- Learners can access only assigned courses/training.
- Org admin/sub-admin can view engagement, completion, time, and gap reports.
- Platform admin sees aggregate org counts and non-org user counts without token.
- Platform admin cannot view detailed organisation page without a valid main-admin-issued, unexpired token.
- Token auto-expires and is revocable.
- Chatbots can perform permitted tasks and all actions are available manually.
- Existing personal-user flows and RAG generation continue to pass regression tests.

---

## 9. Key Risks / Open Questions

- Legal/privacy approach for monitoring and “cheating” signals.
- Exact scope and permissions of organisation token keys.
- Whether platform admin should see org names without token or only aggregate counts.
- SSO requirement for large organisations.
- Data retention periods for session and monitoring events.
- Quota/billing model for organisations.