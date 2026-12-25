# Jinvexa Development Workflow

**Status:** Local workflow baseline in use
**Repositories:** `ECHELONTECH-ORGANISATION/PLATFORM-img` and `ECHELONTECH-ORGANISATION/Jinvexa`
**Developer branch:** `jinvexa-vinayc`

## Repository boundaries

This workspace contains two independent Git repositories. The workspace root is `PLATFORM-img`; the nested `Jinvexa/` folder is its own repository. Always run Git commands in the repository that owns the changed files.

| Repository | Files owned | Branch |
|---|---|---|
| `PLATFORM-img` (workspace root) | `Agents/`, `App/`, `Connectors/`, `Db/`, `Files/`, `Graphs/`, `Vectors/`, `vault/`, `docs/`, Compose and startup files | `jinvexa-vinayc` |
| `Jinvexa` (nested repository) | UI source and assets, `package.json`, `Dockerfile`, `nginx.conf`, Vite configuration | `jinvexa-vinayc` |

A change to both areas needs one commit in each repository. A commit from the workspace root cannot include files owned by the nested UI repository.

## Check state before work

From the workspace root:

```powershell
git status --short --branch
git branch --show-current
git log -1 --format="%h %an %s"

git -C Jinvexa status --short --branch
git -C Jinvexa branch --show-current
git -C Jinvexa log -1 --format="%h %an %s"
```

Fetch and fast-forward both repositories before treating the remote state as current:

```powershell
git fetch origin jinvexa-vinayc
git pull --ff-only origin jinvexa-vinayc

git -C Jinvexa fetch origin jinvexa-vinayc
git -C Jinvexa pull --ff-only origin jinvexa-vinayc
```

If a fetch or pull fails, report the error and do not assume the local tracking ref is current. Check the branch and worktree status before switching branches. Preserve local edits; do not reset or overwrite them to make a checkout succeed.

## Docker Desktop on this workstation

Docker Desktop is installed under `E:\DockerDesktop\app`; its WSL data directory is `E:\DockerDesktop\wsl`. Start it from PowerShell when needed:

```powershell
Start-Process -FilePath 'E:\DockerDesktop\app\Docker Desktop.exe' -WindowStyle Hidden
docker info
```

Do not remove or recreate the Docker WSL data directory to resolve a startup error. Check the Docker Desktop process, WSL status, and daemon endpoint first. The app's `com.docker.service` can be running while the Linux engine is still unavailable.

## Edit, build, and verify

1. Keep each change in its owning repository.
2. Check the UI independently with its package script from the nested repository:

   ```powershell
   Push-Location Jinvexa
   npm install
   npm run build
   Pop-Location
   ```

   `npm run build` runs `tsc -b` followed by `vite build`. If a lockfile is added later, use `npm ci` for clean installs. Review any generated lockfile and include it only when the dependency change is intentional.

3. Validate the Compose file and rebuild the changed service from the workspace root. The UI service is named `jinvexa`:

   ```powershell
   docker compose config --quiet
   docker compose up -d --build jinvexa
   docker compose ps
   ```

   Course generation runs inside `app` (API + ARQ worker via `App/entrypoint.sh`) backed by `jinvexa-redis`; video rendering runs inside `connectors` (low-priority `nice -n 10` FFmpeg + `MEDIA_CONCURRENCY=1`). Rebuild those services with `docker compose up -d --build redis app agents connectors` when changing that pipeline. Use `docker compose up -d --build` for an integrated stack build.

   For backend or infrastructure changes, use `docker compose up -d --build <service>` with the actual service name from `docker-compose.yml`. Omit `--no-deps` when changed services need their dependencies started or updated.

4. Check container health with `docker compose ps`; inspect relevant output with `docker compose logs --tail 100 <service>`. Open the UI at `http://localhost:3000` and exercise the affected flow. Run automated checks when requested or when the change calls for them; report checks that were unavailable.
5. Review the full diff before staging. Stage only requested files and inspect the staged diff for credentials, local state, generated artifacts, and unrelated changes.

## Commit and push

Create a separate commit in each repository only when the user asks for a commit. Use a Conventional Commit message such as `fix(files): route nested media files correctly` or `fix(player): refresh cached chapter videos`.

Platform example:

```powershell
git add <platform-paths>
git diff --cached --check
git diff --cached
git commit -m "fix(scope): describe the platform change"
```

UI example:

```powershell
git -C Jinvexa add <ui-paths>
git -C Jinvexa diff --cached --check
git -C Jinvexa diff --cached
git -C Jinvexa commit -m "fix(scope): describe the UI change"
```

Push only when the user explicitly asks for a push. Confirm the current branch, cleanly review the commit range, and push each repository separately to `jinvexa-vinayc`:

```powershell
git status --short --branch
git log --oneline origin/jinvexa-vinayc..HEAD
git push origin jinvexa-vinayc

git -C Jinvexa status --short --branch
git -C Jinvexa log --oneline origin/jinvexa-vinayc..HEAD
git -C Jinvexa push origin jinvexa-vinayc
```

Never force-push. Do not substitute `jinvexa`, `main`, or another developer branch. If a push is rejected because the branch moved, fetch and integrate the latest remote commit before retrying.

## Files that must stay local

Never commit `.env` files, API keys, Vault data, access tokens, browser profiles, crash dumps, caches, generated media, local databases, or temporary artifacts. Keep these out of both repositories.

## Report work clearly

For each repository changed, report its branch, old and new commit IDs, files changed, and checks performed. State separately whether changes are only local, committed, or pushed. Do not create an empty commit for a repository with no changes.
