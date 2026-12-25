# All Admins UI Enhancement Plan — Role-Based Dashboards, Navigation & Settings

**Status:** Ready to Build  
**Scope:** `Jinvexa` Web UI (`src/components/layout/`, `src/features/admin/`, `src/features/org/`, `src/components/ui/`)  
**Roles Covered:** **Platform Admin** · **Organisation Main Admin** · **Organisation Sub-Admin** · **Organisation Viewer**  
**Goal:** Make every single admin feature **effortless to find, calm on the eyes, and 1–2 clicks away** — with a real **Dashboard home**, clean **Sidebar + Topbar/Navbar + Settings + Footer**, unified Modals/Drawers (zero inline form clutter), and clear role-aware visual cues.

---

## 1. Design Direction (Eye-Pleasing & Effortless)

- **Calm Light Palette (No Visual Noise):**
  - App canvas: `#F6F8FA` · Cards / Topbar / Sidebar: `#FFFFFF` · Soft hover: `#F1F5F9`
  - Hairline borders: `#E5E9F0` (prefer crisp `1px` borders over heavy drop shadows)
  - Primary Ink: `#0F172A` · Body: `#334155` · Muted: `#64748B`
  - Semantic accents *(state & primary action only)*:
    - Cobalt `#0056D2` (active nav, primary CTA) · Soft `#EFF6FF`
    - Emerald `#0E8345` (active / published / completed) · Soft `#ECFDF5`
    - Amber `#B45309` (attention / expiring / risk signal / quota ≥ 70%) · Soft `#FFFBEB`
    - Crimson `#B91C1C` (suspended / revoked / destructive / quota ≥ 90%) · Soft `#FEF2F2`
- **Core UX Rules:**
  1. **Every role lands on a clean `Dashboard` home** showing what matters *right now* + **2–3 one-click quick actions** tailored to their role.
  2. **Zero permanent inline create forms above tables:** every `+ Add / Create / Upload / Generate` button lives **top-right** of the page header and opens a clean **Modal or Slide-Over Drawer**.
  3. **Tables as clean reading surfaces:** sticky `#F8FAFC` header, generous row height (`48px`), `tabular-nums`, single semantic `Badge`, and compact `⋯` overflow menu for secondary actions.
  4. **Clear permission chips:** Sub-Admins see `Scoped · N groups` and Viewers see `Read-only` softly in the workspace header instead of dense warning paragraphs.
  5. **4 states everywhere:** `Skeleton`, `EmptyState` (with icon + CTA), `ErrorState` (with Retry), and populated view.

---

## 2. Unified Chrome — Sidebar, Topbar/Navbar, Settings & Footer

Shared across all 4 admin roles via upgraded `AdminShell`:

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ TOPBAR (56px, sticky, #FFFFFF)                                               │
│ [☰] Jinvexa  /  Workspace  /  Section      [⌘K Search…]  🔔  [Ask AI]  [AV▾] │
├──────────────────┬───────────────────────────────────────────────────────────┤
│ SIDEBAR (240px)  │  WORKSPACE HEADER                                         │
│ ⇄ collapses 68px │  Page Title  [Role/Scope Chip]      [Secondary] [+ CTA]  │
│                  ├───────────────────────────────────────────────────────────┤
│ • Dashboard      │                                                           │
│                  │  Clean Content Canvas (#F6F8FA)                           │
│ [GroupedNav]     │  • KPI strip (hairline cards)                             │
│ • …              │  • Quick action cards / charts                            │
│                  │  • Crisp searchable tables (Modals/Drawers for forms)     │
│ • Settings       │                                                           │
│ ──────────────── │                                                           │
│ Workspace Card   ├───────────────────────────────────────────────────────────┤
│ Quota Mini-Bar   │ FOOTER (44px): © 2026 Jinvexa · ● Status  Docs · Legal    │
└──────────────────┴───────────────────────────────────────────────────────────┘
```

### Navigation Map by Role

| Role | Sidebar Sections |
|---|---|
| **Platform Admin** | `Dashboard` · **CATALOG:** `Curated Courses`, `Quality History` · **TENANTS:** `Organisations` · **ACCOUNT:** `Settings` |
| **Org Main Admin** | `Dashboard` · **WORKSPACE:** `People`, `Groups & Invites` · **LEARNING:** `Documents`, `Courses`, `Assignments` · **INSIGHTS:** `Reports` · **GOVERNANCE:** `Access Tokens`, `Audit Logs` · **ACCOUNT:** `Settings` |
| **Org Sub-Admin** *(scoped)* | `Dashboard` · **WORKSPACE:** `People` *(add learners in scope)*, `Groups` *(view)* · **LEARNING:** `Documents` *(view)*, `Courses` *(view)*, `Assignments` *(assign in scope)* · **INSIGHTS:** `Reports` · **GOVERNANCE:** `Audit Logs` · **ACCOUNT:** `Settings` |
| **Org Viewer** *(read-only)* | `Dashboard` · **WORKSPACE:** `People` *(view + reports)*, `Groups` *(view)* · **LEARNING:** `Documents` *(view)*, `Courses` *(view)*, `Assignments` *(view)* · **INSIGHTS:** `Reports` · **GOVERNANCE:** `Audit Logs` · **ACCOUNT:** `Settings` |

---

## 3. Phase-by-Phase Build Plan

### Phase 1 — Upgraded `AdminShell`, Topbar, Sidebar, Settings Shell & Footer
**Goal:** Give every admin role effortless global chrome and consistent spacing.
- Split `src/components/layout/AdminShell.tsx` into clean, maintainable components:
  - `AdminTopbar.tsx` — breadcrumbs, `⌘K` Command Palette button, **Notification bell popover** (overdue, pending invites, failed checks, quota warnings), **Ask AI** pill *(for Org roles)*, and **Account dropdown menu** (`Profile`, `Settings`, `Keyboard shortcuts`, `Sign out`).
  - `AdminSidebar.tsx` — collapsible (`240px ↔ 68px` with tooltips), active cobalt left rail, section count badges (`tabular-nums`), bottom **Workspace card** with org/platform name + compact quota mini-bar (`Cobalt <70%` / `Amber 70–89%` / `Red ≥90%`).
  - `AdminFooter.tsx` — slim `44px` utility footer with live `/api/health` indicator dot, `Help & Docs`, `Support`, `Privacy`, and `Terms` links.
  - `AdminPageHeader.tsx` — standardized title, 1-line subtitle, subtle role/scope chip, secondary actions, and **one** primary CTA.
  - `CommandPalette.tsx` — `⌘K` / `Ctrl+K` quick jump across **pages AND key actions** (*Add Learner*, *Create Group*, *Upload Document*, *Onboard Organisation*, *Open Settings*, *Ask AI*).
- **Verification:** Sidebar collapse persists across reloads, mobile `< 768px` drawer opens/closes smoothly with `ESC`, keyboard focus traps work in every dialog.

---

### Phase 2 — Platform Admin Dashboard, Curated Courses, Quality & Settings
**Goal:** Turn the 2-tab Platform Admin view into a calm, executive multi-section console.
- **`Dashboard` (new home):**
  - 4 hairline KPI cards: `Organisations`, `Personal Users`, `Org Learners`, `Curated Courses`.
  - Split visual row: Organisation status breakdown (`active` / `suspended` / `expired`) + Quality checks summary.
  - **One-click Quick Action cards:** *Onboard Organisation*, *Upload Curated Document*, *Review Failed Checks*.
- **`Curated Courses`:**
  - Move *Upload Curated Document* out of the page body into a clean **Slide-Over Drawer** triggered from header `+ Upload Document`.
  - Clean filter toolbar (`Search`, `Category`, `Show archived`) + structured table (`Title`, `Category`, `Quality`, `Expiry`, `⋯` actions menu: *View Document*, *Chat about Doc*, *Generate Course*, *Recheck*, *Archive/Restore*, *Delete*).
- **`Quality History` (dedicated tab):**
  - Full run distribution chart, status filter pills, and clean run log table with quick Retry/View links.
- **`Organisations` (`PlatformOrgsPanel.tsx`):**
  - Keep the clean **Onboard Organisation Modal**, upgrade row actions to crisp `⋯` overflow menu (`Reissue Setup Link`, `Unlock Details`, `Suspend / Reactivate`), and polish quota progress bars with warning tooltips.
- **`Settings` (new tab):**
  - Account overview (username, role, session info), default onboarding/governance preferences, notification toggles, and **Appearance / Density** toggle (`Comfortable` / `Compact` stored in `localStorage`).
- **Verification:** All existing Platform Admin actions (upload, view doc, RAG chat, generate, recheck, archive/restore, delete, onboard, suspend/reactivate, token unlock) work identically with fewer clicks.

---

### Phase 3 — Organisation Admin Console (Main Admin, Sub-Admin & Viewer)
**Goal:** Eliminate inline form clutter across all Org sections and make every role feel purpose-built.
- **`Dashboard` (new home — role-aware):**
  - Hairline KPI grid (Main Admin sees `Sub-admins`, Sub-Admin sees scoped group counts, Viewer sees read-only overview).
  - Activity bar chart + Risk Signals amber callout banner (`View in Reports →`).
  - Role-tailored **Quick Actions** row (*Add Learner*, *Create Group*, *Upload Document*, *Assign Course*, *Create Token* — shown only when permitted!).
- **`People`:**
  - Header CTAs: `+ Add Member` (opens Modal) + `Import CSV` *(Main Admin only — opens Drawer with preview & downloadable row errors)*.
  - Clean searchable/filterable table (`Name`, `Username`, `Role`, `Category`, `Dept`, `Status`, `⋯` menu: *Candidate Report*, *Remove*).
- **`Groups & Invites`:**
  - Clean two-column layout: **Groups** (header `+ Create Group` modal) + **Registration Links** (header `+ Create Invite Link` modal, one-click copy banner, `Revoke` action).
- **`Documents`:**
  - Header `+ Upload Document` Drawer *(Main Admin)* with drag-drop zone; clean table showing Title, Type, Version, Status badge, Date.
- **`Courses & Training`:**
  - Header `+ Generate Syllabus` Modal *(Main Admin)*; clean card/table grid with status pill (`draft` / `published`), expandable syllabus preview + citations, and one-click `Approve & Publish`.
- **`Assignments`:**
  - Header `+ Assign Course` Modal *(Main & Sub-Admin)*; upgrade stacked divs to a clean table (`Course`, `Target`, `Audience`, `Due Date`, `Status`).
- **`Reports`:**
  - Sub-tabs (`Progress Summary`, `Risk Signals`) with crisp KPI cards, explainable risk signal cards (*"Signal, not proof"*), and header `Export CSV` button.
- **`Access Tokens` *(Main Admin only)*:**
  - Header `+ Create Token` Modal (label + `expires_at` date picker), copy-once green callout banner, and clean table (`Label`, `Prefix`, `Expires`, `Status`, `Revoke`).
- **`Audit Logs`:**
  - Clean filterable table (`Time`, `Actor`, `Role`, `Action`, `Target`, `Source` badge: `Ask AI` / `UI`).
- **`Settings` (new tab — role-aware):**
  - **Organisation Profile** *(Main Admin editable, others read-only)*: Org name, type, domain, plan/quota utilization bars.
  - **Personal Preferences** *(all roles)*: Display density (`Comfortable` / `Compact`), sidebar default state, session details & sign out.
- **Contextual Ask AI Drawer:**
  - Keep the sleek slide-over drawer with section-specific quick prompts, Markdown responses, and inline `Confirm` / `Cancel` destructive action cards.
- **Verification:** Confirm every single RBAC boundary (`org_main_admin` vs `org_sub_admin` vs `org_viewer`) stays 100% intact.

---

### Phase 4 — Accessibility, Responsive Polish & Live Visual QA
**Goal:** Zero rough edges across desktop, tablet, and mobile.
- Verify every form control has explicit `id`, `name`, and `<label htmlFor>`.
- Verify responsive layouts at **`1440px`** (desktop), **`1024px`** (tablet icon rail), and **`390px`** (mobile drawer + scrollable tables).
- Run `npm run build` (`tsc -b && vite build` — `0` errors, initial chunk stays small).
- Click-through test all 4 roles live on `http://localhost:3000`:
  - `jinvexa-admin` (Platform Admin)
  - `apex-admin` (Main Admin)
  - `apex-hod` (Sub-Admin)
  - Viewer account (read-only)

---

## 4. Acceptance Checklist

```text
[ ] Every role (Platform, Main, Sub, Viewer) lands on a clean role-aware Dashboard home
[ ] Shared AdminShell has Topbar (breadcrumbs, ⌘K, bell, Ask AI, account menu), collapsible Sidebar (with quota card), and slim Utility Footer
[ ] All 4 roles have a working Settings tab (Org profile + quota view + density/display preferences)
[ ] All permanent inline create forms replaced by clean header CTAs opening Modals/Drawers
[ ] All stacked div lists upgraded to consistent hairline tables with Badge status pills & ⋯ menus
[ ] Strict RBAC scoping preserved (no action leakage for Sub-Admin or Viewer)
[ ] Zero internal tech-stack labels exposed anywhere in the UI
[ ] Zero missing label/id/name console warnings
[ ] Desktop (1440px), tablet (1024px), and mobile (390px) verified cleanly
[ ] `npm run build` passes with 0 errors and UI CI stays green
```
