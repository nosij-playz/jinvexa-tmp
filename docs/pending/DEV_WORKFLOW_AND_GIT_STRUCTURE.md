# Jinvexa Developer Workflow & Git Branching Structure

**Status:** Active Engineering Standard  
**Applies To:** All developers & AI-assisted coding sessions working inside `D:\Jinvexa`  
**Core Rule:** Always inspect the latest commit `HEAD` on the current branch before editing or committing, and route **every change strictly to its matching repository and developer branch**.

---

## 1. Repository & Branch Mapping

| Layer | Local Path | GitHub Repository | Vinay's Developer Branch | Protected / Integration Branches |
|---|---|---|---|---|
| **Web UI (Frontend)** | `D:\Jinvexa\Jinvexa` | `ECHELONTECH-ORGANISATION/Jinvexa` | **`junvexa-vinay`** | `main` *(do not push directly without review)* |
| **Platform (Backend, Agents, Media, DB, Docs, Infra)** | `D:\Jinvexa` *(synced via clean clone)* | `ECHELONTECH-ORGANISATION/PLATFORM-img` | **`junvexa-vinay`** | `jinvexa` (integration) / `main` *(do not push directly without review)* |

> **Note on existing branch naming:** Both repositories previously had commits on `jinvexa-vinayc` (and `jinvexa` on `PLATFORM-img`). Confirm before pushing whether work should target **`junvexa-vinay`** exclusively (new standard) or be merged into `jinvexa-vinayc` / `jinvexa` / `main` via Pull Request. **Never silently push to another developer's branch.**

### Strict File → Repository Routing Rules

| Changed Path | Must Commit To |
|---|---|
| `Jinvexa/src/**`, `Jinvexa/public/**`, `Jinvexa/package.json`, `Jinvexa/nginx.conf`, `Jinvexa/Dockerfile`, `Jinvexa/vite.config.*` | **`Jinvexa`** (`junvexa-vinay`) |
| `Agents/**`, `App/**`, `Connectors/**`, `Db/**`, `Vectors/**`, `Graphs/**`, `FILES/**`, `docs/**`, `docker-compose.yml` | **`PLATFORM-img`** (`junvexa-vinay`) |
| `.env`, credentials, API keys, local caches, temporary test artifacts | **NEVER commit anywhere** |

---

## 2. Mandatory "Check Latest HEAD" Protocol (Before Every Task)

Before editing **any** file, committing, or pushing, **always** check the latest remote and local state in **both** repos:

```powershell
# 1. Check UI repository (Jinvexa)
git -C D:\Jinvexa\Jinvexa fetch origin
git -C D:\Jinvexa\Jinvexa branch --show-current
git -C D:\Jinvexa\Jinvexa status --short
git -C D:\Jinvexa\Jinvexa log --oneline -n 5 HEAD
git -C D:\Jinvexa\Jinvexa log --oneline -n 5 origin/junvexa-vinay

# 2. Check Platform repository (PLATFORM-img clean sync clone)
git -C <platform_sync_path> fetch origin
git -C <platform_sync_path> branch --show-current
git -C <platform_sync_path> status --short
git -C <platform_sync_path> log --oneline -n 5 HEAD
git -C <platform_sync_path> log --oneline -n 5 origin/junvexa-vinay
```

### Guardrails
1. **Verify branch name first:** Confirm `git branch --show-current` equals **`junvexa-vinay`**. If not, switch to or create it from the latest integration HEAD before committing.
2. **Pull / rebase before starting:** If `origin/junvexa-vinay` is ahead of local `HEAD`, run `git pull --ff-only origin junvexa-vinay` (or `git rebase origin/junvexa-vinay` if local commits exist).
3. **Zero force-push:** Never use `git push --force` on shared branches (`main`, `jinvexa`, `jinvexa-vinayc`, `junvexa-vinay`).
4. **Never lose untracked/uncommitted work:** Review `git status --short` before switching branches or syncing files.

---

## 3. Daily Development Flow Inside This System

```text
1. FETCH & CHECK HEAD   → Confirm latest commit on junvexa-vinay in both repos
2. BUILD IN D:\Jinvexa  → Make UI edits in D:\Jinvexa\Jinvexa, platform edits in D:\Jinvexa\*
3. REBUILD & TEST LOCAL → docker compose up -d --build --no-deps <changed_services>
4. VERIFY               → tsc -b && vite build (UI) / unit tests & live checks (Platform)
5. ROUTE & COMMIT       → UI changes → Jinvexa (junvexa-vinay)
                          Backend/docs/infra → PLATFORM-img (junvexa-vinay)
6. PUSH                 → git push origin junvexa-vinay (only to the matching repo & branch)
7. REPORT               → Always log: repo name, branch, old HEAD → new HEAD, files changed, tests run
```

### First-Time Setup of `junvexa-vinay` (If Not Yet Created on Remote)
```powershell
# UI Repo
git -C D:\Jinvexa\Jinvexa checkout -b junvexa-vinay
git -C D:\Jinvexa\Jinvexa push -u origin junvexa-vinay

# Platform Repo
git -C <platform_sync_path> checkout -b junvexa-vinay
git -C <platform_sync_path> push -u origin junvexa-vinay
```

---

## 4. Commit Message Standard (Conventional Commits)

Format: `<type>(<scope>): <concise imperative summary>`

| Type | When to Use | Example |
|---|---|---|
| `feat` | New capability | `feat(ui): add collapsible AdminSidebar and AdminTopbar` |
| `fix` | Bug fix | `fix(video): lock scene durations to per-scene ffprobe audio` |
| `refactor` | Code restructure, no behavior change | `refactor(org): extract DataTable bulk actions bar` |
| `docs` | Documentation & plans only | `docs: add developer git workflow and branch standard` |
| `test` | Unit or E2E test updates | `test(video): verify uneven scene audio-video sync` |
| `chore` | Config, build, maintenance | `chore(docker): pin Inter and JetBrains Mono font install` |

Keep UI commits **separate** from Platform commits—never bundle unrelated fixes into a single giant commit.

---

## 5. Sync & Merge Flow (Developer Branch → Integration → Main)

```mermaid
flowchart LR
    A["junvexa-vinay\n(Vinay's dev branch)"] -->|"Pull Request + CI green"| B["jinvexa / integration\n(Staging & QA)"]
    B -->|"UAT sign-off + release tag"| C["main\n(Production)"]
```

- **Developer branch (`junvexa-vinay`):** All daily development, fixes, and commits go here first.
- **Integration (`jinvexa` / `jinvexa-vinayc`):** Updated via fast-forward or Pull Request after local build + tests pass.
- **Production (`main`):** Updated only from verified, tested commits with green checks and explicit release approval.

---

## 6. Pre-Commit & Pre-Push Checklist

Every commit/push session must verify:

```text
[ ] Latest HEAD checked via `git fetch origin` + `git log -n 5` on current branch
[ ] Current branch confirmed as `junvexa-vinay` (for Vinay's work)
[ ] UI files staged ONLY in `ECHELONTECH-ORGANISATION/Jinvexa`
[ ] Backend/Agents/Connectors/DB/Vectors/Graphs/Docs staged ONLY in `ECHELONTECH-ORGANISATION/PLATFORM-img`
[ ] No `.env`, secrets, API keys, temp files, or debug dumps staged
[ ] Relevant containers rebuilt and verified (`tsc -b && vite build` / unit tests)
[ ] Commit message follows Conventional Commits format
[ ] Pushed cleanly without `--force`
[ ] Summary logged with Repo, Branch, Commit SHA (old → new), and verification result
```
