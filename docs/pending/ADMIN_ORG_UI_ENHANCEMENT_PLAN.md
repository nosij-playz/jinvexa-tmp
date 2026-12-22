# Organisation & Admin UI Enhancement Plan (SaaS App Shell)

**Status:** Master UI Blueprint — Ready for Implementation  
**Scope:** `src/components/layout/`, `src/features/admin/AdminPage.tsx`, `src/features/org/PlatformOrgsPanel.tsx`, and `src/features/org/OrgAdminConsole.tsx`  
**Design Benchmarks:** **Linear** (restraint & sidebar navigation), **Stripe Dashboard** (dense data tables & sticky toolbars), **Vercel** (monochrome surfaces, color = state only), **Attio** (AI as a native workspace surface)  
**Goal:** Transform Jinvexa’s Platform Admin and Organisation Admin experiences from flat top-tabbed pages into a **cohesive, enterprise-grade B2B SaaS console** with a proper **Header/Topbar, collapsible Left Sidebar, sub-navigation, breadcrumbs, Command Palette (`⌘K`), contextual drawers, and clean Footer**.

---

## 1. Honest Current-State Audit

| Area | Current State | Why It Feels Less SaaS-Grade |
|---|---|---|
| **Shell / Chrome** | Reuses `TopNavbar.tsx` + horizontal underline tabs inside `max-w-7xl` | All 9 Org Admin sections compete inside one horizontal row; no dedicated workspace sidebar or persistent chrome. |
| **Navigation** | Flat tab bar inside `OrgAdminConsole.tsx` and 2 top tabs inside `AdminPage.tsx` | Doesn't scale as features grow; lacks logical grouping (*Workspace*, *Learning*, *Analytics*, *Governance*). |
| **Topbar / Header** | Basic navbar links without breadcrumbs, global search (`⌘K`), notifications, or workspace switcher | Admins lose orientation in deep views and have no fast jump to a member, group, org, or course. |
| **Footer** | Standard marketing/learner `Footer.tsx` | Enterprise consoles need a slim, calm utility footer (version, status indicator, support/docs/legal links) — never a chunky marketing footer. |
| **Data Tables** | Tables work functionally, some inline forms sit directly above tables | Missing sticky table headers, saved filter bars, row selection/bulk actions, and consistent right-aligned numeric columns. |
| **Ask AI** | Slide-over drawer triggered by header button | Can be elevated with contextual quick-prompts per active section, inline action previews, and `full_name` table rendering. |
| **Form Accessibility** | A few raw `/admin` inputs lack matching `id`/`name`/`<label>` | Fails screen-reader & autofill hygiene. |

---

## 2. Target Architecture — Unified `AdminShell`

Introduce a dedicated **`AdminShell`** used by both **Platform Admin** (`/admin/*`) and **Organisation Admin** (`/org/*` / console), completely separate from the learner `AppShell` and marketing page:

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│  TOPBAR (56px, sticky, #FFFFFF, 1px bottom border #E5E9F0)                   │
│  [☰] Jinvexa  /  Organisations  /  Apex Engineering   [⌘K Search…]  🔔  [AI] │
├──────────────────┬───────────────────────────────────────────────────────────┤
│                  │                                                           │
│  SIDEBAR (240px) │  MAIN WORKSPACE (fluid, #F6F8FA canvas, p-6 lg:p-8)       │
│  Collapsible →   │                                                           │
│  68px icon rail  │  ┌─ Page Header ───────────────────────────────────────┐  │
│                  │  │  Title · subtitle          [Secondary]  [+ Primary] │  │
│  Workspace       │  └─────────────────────────────────────────────────────┘  │
│  • Overview      │                                                           │
│  • People        │  ┌─ Sticky Filter Toolbar (when table view) ───────────┐  │
│  • Groups        │  │  [Search…]  [Role ▾]  [Status ▾]      [Export CSV]  │  │
│                  │  └─────────────────────────────────────────────────────┘  │
│  Learning        │                                                           │
│  • Documents     │  ┌─ Primary Content Surface (#FFFFFF, hairline) ───────┐  │
│  • Courses       │  │                                                     │  │
│  • Assignments   │  │   Dense Stripe-style DataTable / Master-Detail      │  │
│                  │  │                                                     │  │
│  Insights        │  └─────────────────────────────────────────────────────┘  │
│  • Reports       │                                                           │
│  • Risk Signals  │                                                           │
│                  │                                                           │
│  Governance      │                                                           │
│  • Access Tokens ├───────────────────────────────────────────────────────────┤
│  • Audit Logs    │  ADMIN FOOTER (44px, calm hairline)                       │
│  • Settings      │  Jinvexa Console · ● All systems operational  Docs · Legal│
│                  │                                                           │
│  ──────────────  │                                                           │
│  [Org Avatar]    │                                                           │
│  Apex Eng.       │                                                           │
│  College · Pro   │                                                           │
│  [⇄ Sign out]    │                                                           │
└──────────────────┴───────────────────────────────────────────────────────────┘
```

### New Layout Primitives (`src/components/layout/`)
| File | Responsibility |
|---|---|
| `AdminShell.tsx` | Grid shell managing sidebar collapse state (`localStorage`), mobile drawer overlay, skip-to-content link, topbar, main scroll region, optional right drawer (`Ask AI`), and slim footer. |
| `AdminSidebar.tsx` | Grouped navigation sections, active cobalt left rail (`3px`), badge counters (`tabular-nums`), collapse toggle (`240px ↔ 68px` icon rail with tooltips), workspace identity card, and account footer. |
| `AdminTopbar.tsx` | Sticky `56px` bar with mobile menu toggle, dynamic breadcrumbs, `⌘K` Command Palette trigger, notification bell popover, **Ask AI** pill button, quota health dot, and profile menu. |
| `AdminFooter.tsx` | Slim `44px` utility footer: brand + build/console label, live status dot (`All systems operational`), Help/Docs, Terms, Privacy, Support links. |
| `CommandPalette.tsx` | `⌘K` / `Ctrl+K` modal for instant jumps across pages, organisations, people, groups, courses, and quick actions (*Create Group*, *Add Member*, *Generate Token*, *Ask AI*). |
| `AdminPageHeader.tsx` | Standardized header inside every admin section: page title, 1-line description, status badge, secondary actions, and **exactly one** primary CTA. |

---

## 3. Navigation Structure (Role-Scoped)

### 3.1 Organisation Admin Sidebar (`OrgAdminConsole.tsx`)
Grouped cleanly instead of 9 flat horizontal tabs (each item gated strictly by RBAC permissions for Main Admin vs Sub-Admin):

- **WORKSPACE**
  - `Overview` — KPI strip, activity feed, quota summary, risk alert callout
  - `People` — Members directory, bulk CSV import drawer, pending invites count badge
  - `Groups & Invites` — Master-detail group list, public invite forms, status tracking
- **LEARNING**
  - `Documents` — Reference library, processing status, version history, drag-drop upload
  - `Courses & Training` — RAG course builder, generation status, publish workflow
  - `Assignments` — Enrollment rules, deadlines, mandatory flags, overdue badge
- **INSIGHTS**
  - `Reports` — Progress, Time Spent, Knowledge Gaps (exportable CSV)
  - `Risk Signals` — Amber count badge, explainable signal drawer (*"Signal, not proof"*)
- **GOVERNANCE** *(Main Admin only unless explicitly delegated)*
  - `Access Tokens` — Create/revoke date-based `expires_at` org unlock tokens
  - `Audit Logs` — Immutable activity log with `Ask AI` / `Manual` source badges
  - `Settings` — Org profile, branding/logo, security, plan & quota summary

### 3.2 Platform Admin Sidebar (`AdminPage.tsx` + `PlatformOrgsPanel.tsx`)
- **PLATFORM**
  - `Overview` — Platform-wide org count, personal users (`org_id = null`), active courses, system health
  - `Organisations` — Registry table, onboard new org drawer, setup links, suspend/reactivate, token-gated unlock
  - `Curated Courses` — Upload reference docs, category filters, expiry tracking, view doc modal, RAG doc chatbot
- **GOVERNANCE**
  - `Governance & Tokens` — Recent unlock events, expired/suspended org alerts
  - `Audit Logs` — Cross-platform onboarding, suspension, and curated-content events
  - `System Status` — Pipeline health indicators (business-friendly labels only — **never expose internal tech stack names** like Airflow/DAG/Vault/PostgreSQL/fastembed/NVIDIA/Groq)

---

## 4. Minute-Detail Component Standards

### 4.1 Header / Topbar (`56px` height)
- Pure white `#FFFFFF` background with subtle `1px solid #E5E9F0` bottom border (no heavy shadow).
- **Breadcrumbs:** clickable parent segments (`Console / Organisations / Apex Engineering`), current page in `#0F172A` semibold.
- **Global Search / `⌘K` button:** subtle `#F6F8FA` rounded input look showing `⌘K` keycap chip.
- **Notifications popover:** overdue assignments, newly submitted group forms, failed document ingestions, quota warnings (`≥ 80%`).
- **Ask AI button:** clean compact pill with subtle cobalt icon — opens contextual right drawer without covering navigation.
- **Account dropdown:** avatar initials, full name, role badge (*Platform Admin* / *Main Admin* / *Sub-Admin*), Keyboard shortcuts (`?`), Profile/Security, Sign out.

### 4.2 Sidebar (`240px` expanded / `68px` collapsed)
- Pure white `#FFFFFF` or ultra-soft `#FAFBFC` with `1px solid #E5E9F0` right border.
- Section headings: `11px` uppercase, `0.06em` tracking, `#64748B` muted ink.
- Active state: soft `#EFF6FF` pill fill + `#0056D2` text/icon + `3px` cobalt left edge rail.
- Hover state: subtle `#F1F5F9` background (`150ms` transition).
- Collapsed mode: centered `20px` icons with native accessible tooltip labels on hover/focus.
- Mobile (`< 1024px`): slide-out overlay drawer with dimmed backdrop + `ESC` to close.
- **Footer card inside sidebar:** workspace logo/initial, org name, plan tier chip, compact quota mini-bar (Cobalt `<70%`, Amber `70–89%`, Red `≥90%`).

### 4.3 Sub-Navigation & Content Headers
- Use underline sub-tabs **only** inside a single section (e.g., inside `Reports`: `Progress | Time Spent | Gaps | Risk Signals`) — never as the primary top-level navigation.
- Every primary action (e.g., `+ Add Member`, `+ Onboard Organisation`, `+ Upload Document`, `+ Create Token`) sits **top-right** of `AdminPageHeader` and opens a clean **Modal or Right Drawer** instead of cluttering the page with permanent inline forms.

### 4.4 Tables & Bulk Operations (Stripe Standard)
- Sticky table header (`#F8FAFC` subtle tint, `12px` uppercase muted labels).
- Right-aligned numeric columns with `tabular-nums`.
- Single semantic `Badge` component mapping status → color (`success`, `warning`, `danger`, `info`, `neutral`).
- Row hover tint + compact overflow menu (`⋯`) for secondary actions (Edit, Setup Link, Revoke, Suspend) — eliminate walls of buttons in every row.
- Multi-select checkboxes with floating bottom action bar (*"3 selected — Assign Course · Export CSV · Deactivate"*).
- Mandatory **4 async states** everywhere: `SkeletonTable`, `EmptyState` (with icon + single CTA), `ErrorState` (with Retry), and populated table.

### 4.5 Ask AI Native Drawer
- Right slide-over (`420px` desktop, full width mobile) with persistent open/close state.
- Header shows current context chip (e.g., `Viewing: People · Apex Engineering`).
- Context-aware **suggested prompt chips** that change automatically based on the active sidebar section.
- Fix member table output to display **`full_name`** instead of `username`.
- Clear inline confirmation cards for destructive actions (`Confirm` / `Cancel`).

### 4.6 Slim Utility Footer (`44px`)
- Quiet, single-row layout matching the main canvas background with a `1px` top hairline border.
- Left: `© 2026 Jinvexa Console` + version tag.
- Center/Right: subtle green status indicator (`All systems operational`), `Help & Docs`, `Support`, `Privacy`, `Terms`.

---

## 5. Responsive Breakpoints & Accessibility

| Viewport | Layout Behavior |
|---|---|
| **`≥ 1280px` (Desktop)** | Full `240px` sidebar (collapsible to `68px`), sticky topbar, optional `420px` Ask AI drawer side-by-side. |
| **`768px – 1279px` (Tablet)** | Sidebar defaults to `68px` icon rail (expandable); KPI grids collapse to `2×2`; table secondary columns hide gracefully. |
| **`< 768px` (Mobile)** | Sidebar becomes slide-out drawer; breadcrumbs truncate cleanly; action buttons stack inside header; tables scroll horizontally with sticky first column. |

**WCAG 2.1 AA Requirements:**
- Every form control paired with explicit `id`, `name`, and `<label htmlFor>` (fixes current `/admin` form warnings).
- Skip-to-content link at top of `AdminShell`.
- Full keyboard navigation: `⌘K` Command Palette, `ESC` closes drawers/modals, `ArrowUp`/`ArrowDown` in menus, `[` toggles sidebar collapse.
- Focus traps inside every Modal, Drawer, and `ConfirmDialog`.
- Minimum `4.5:1` contrast ratio across all text and semantic badges.

---

## 6. Design Tokens to Keep Consistent

- **Surfaces:** App canvas `#F6F8FA`, Cards/Sidebar/Topbar `#FFFFFF`, Subtle fill `#F1F5F9`
- **Borders:** Hairline `#E5E9F0`, Strong `#CBD5E1`
- **Ink:** Primary `#0F172A`, Body `#334155`, Muted `#64748B`
- **State Colors (state only — never decorative):**
  - Primary / Active: `#0056D2` (soft `#EFF6FF`)
  - Success: `#0E8345` (soft `#ECFDF5`)
  - Warning / Attention: `#B45309` (soft `#FFFBEB`)
  - Danger / Blocked / Destructive: `#B91C1C` (soft `#FEF2F2`)
- **Typography:** `Plus Jakarta Sans` / `Inter` (`tabular-nums` on every KPI and table figure), `JetBrains Mono` for tokens, IDs, and setup URLs.
- **Spacing Scale:** `56px` topbar · `240px / 68px` sidebar · `44px` footer · `24–32px` page padding · `16px` card padding · `1px` crisp borders over heavy shadows.

---

## 7. Phased Implementation Plan

| Phase | Deliverable | Files | Est. Effort |
|---|---|---|---|
| **Phase 1 — App Shell** | Build `AdminShell`, `AdminSidebar`, `AdminTopbar`, `AdminFooter`, `AdminPageHeader` with collapse + mobile drawer + `localStorage` persistence | `src/components/layout/Admin*.tsx` | 1 day |
| **Phase 2 — Org Admin Migration** | Move `OrgAdminConsole.tsx` into `AdminShell` with grouped 4-section sidebar, RBAC visibility, underline sub-tabs inside `Reports`, and move inline create forms into Modals/Drawers | `src/features/org/OrgAdminConsole.tsx` | 1–1.5 days |
| **Phase 3 — Platform Admin Migration** | Move `AdminPage.tsx` & `PlatformOrgsPanel.tsx` into `AdminShell`, add Platform Overview home, fix missing `<label>`/`id`/`name` attrs, move Onboard Org form to clean slide-over drawer | `src/features/admin/AdminPage.tsx`, `src/features/org/PlatformOrgsPanel.tsx` | 1 day |
| **Phase 4 — `⌘K`, Bulk Actions & Ask AI Polish** | Ship `CommandPalette.tsx`, table sticky headers + overflow menus + bulk action bar, contextual Ask AI prompt chips, and `full_name` table fix | `src/components/layout/CommandPalette.tsx`, `src/components/ui/DataTable.tsx` | 1 day |
| **Phase 5 — Responsive, A11y & Visual QA** | Verify `1440px`, `1024px`, and `390px` viewports, keyboard shortcuts, focus traps, contrast, and full live browser click-through | All admin/org views | 0.5 day |
| **Total** | | | **~4.5–5 focused days** |

---

## 8. Acceptance Checklist

```text
[ ] Both Platform Admin and Org Admin share AdminShell (Topbar + Sidebar + Footer)
[ ] Sidebar collapses smoothly (240px <-> 68px) and persists across reloads
[ ] Mobile (< 768px) opens sidebar as slide-out drawer with backdrop & ESC close
[ ] Topbar shows live breadcrumbs, ⌘K trigger, notifications, Ask AI, and profile menu
[ ] All 9 Org Admin sections grouped cleanly with strict RBAC visibility for Sub-Admins
[ ] Primary create actions live in AdminPageHeader and open clean Modals/Drawers
[ ] Every async table implements Skeleton, EmptyState, ErrorState (with Retry), and populated state
[ ] All status indicators use one unified Badge component (color = state only)
[ ] Zero missing label/id/name warnings in browser console across /admin and org console
[ ] Zero internal tech-stack labels exposed anywhere in the UI
[ ] Slim 44px utility footer renders calmly with status dot and Help/Legal links
```
