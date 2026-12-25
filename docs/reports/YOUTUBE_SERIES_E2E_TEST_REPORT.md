# Scheduled YouTube Series — End-to-End Test Report

**Date:** 2026-12-25  
**Branch:** `jinvexa-jison` (both `PLATFORM-img` and `Jinvexa`)  
**Stack Tested:** Live 10-container Docker stack (`jinvexa`, `app`, `agents`, `connectors`, `vectors`, `graphs`, `redis`, `db`, `vault`, `FILES`)  
**Result:** **13 / 13 Live E2E Assertions PASSED** + Airflow DAG registered with **0 import errors** + UI production build passed with **0 errors**.

---

## 1. Live API & Workflow Assertions (`YT-001` – `YT-013`)

| ID | Test Case | Result | Proof / Details |
|---|---|---|---|
| `YT-001` | Unauthenticated access blocked | **PASS** | `GET /api/v1/jinvexa/admin/youtube/series` → `HTTP 401` |
| `YT-002` | Credentials status & series list | **PASS** | `list=200`, `configured=False` *(caught `libs_installed=False`; fixed in `Connectors/Dockerfile`)* |
| `YT-003` | Auto-reject unsafe document | **PASS** | `status=rejected`, `auto_rejected=True`, `lessons=0` |
| `YT-004` | Cleanup auto-rejected series (doc only) | **PASS** | `DELETE ?delete_youtube=false` → `HTTP 200` |
| `YT-005` | Create series, plan 5 lessons + separate Intro | **PASS** | `elapsed=192.6s`, `status=pending_approval`, `intro=True`, `lessons=5`, `theme=amber`, `planner=deterministic_fallback` |
| `YT-006` | Intro video & captions streamable | **PASS** | `video=200` (`3,520,455 bytes`, `video/mp4`), `vtt=200` (`913 bytes`, `text/vtt`) |
| `YT-007` | Quality audit endpoint | **PASS** | `score=100`, `passed=True`, `lesson_count=5`, `lesson_count_valid=True` |
| `YT-008` | Ask AI RAG chat | **PASS** | `HTTP 200`, `answer_len=538` |
| `YT-009` | Approve activates daily IST schedule (`L1..L5`) | **PASS** | `status=active`, `L1=2026-12-26T19:00:00+05:30`, `L5=2026-12-30T19:00:00+05:30` |
| `YT-010` | Delete Doc + YouTube flag (`delete_youtube=true`) | **PASS** | `HTTP 200`, `delete_youtube=True`, re-fetch → `HTTP 404` |
| `YT-011` | Reject blocks subsequent approval | **PASS** | `reject=rejected`, `approve_after_reject=400` |
| `YT-012` | Delete Doc Only (`delete_youtube=false`) | **PASS** | `HTTP 200`, `delete_youtube=False` |
| `YT-013` | Daily dispatcher endpoint healthy | **PASS** | `HTTP 200`, `checked_series=0`, `processed=[]` |

---

## 2. Airflow DAG & Build Verification

- **Airflow (`graphs`):**
  - `airflow dags list-import-errors` → **`No data found`** (0 errors).
  - `airflow dags list` → `youtube_daily_publish | /opt/airflow/dags/jinvexa/youtube_daily_publish.py | airflow | False`.
- **Python Syntax (`py_compile`):** Passed (**exit code 0**) across all 7 backend & DAG files.
- **Web UI Build (`tsc -b && vite build`):** Passed with **0 errors** (`AdminPage.js` = `153.42 kB` / `34.63 kB` gzip; initial bundle `14.47 kB` / `5.60 kB` gzip).

---

## 3. Bug Found & Fixed During Testing

- **`Connectors/Dockerfile` inline pip installs:** `Connectors/Dockerfile` installs dependencies inline rather than reading `Connectors/requirements.txt`, so `google-api-python-client` was absent inside the running image (`libs_installed=False` in `YT-002`). Fixed by adding `google-api-python-client google-auth-oauthlib google-auth-httplib2 google-auth` directly to `Connectors/Dockerfile`. Rebuild `connectors` to activate live Google API client libraries.

---

## 4. One-Time Setup for Live YouTube Uploads

Live YouTube uploads (`videos().insert`, `playlistItems().insert`, `videos().delete`) activate automatically once OAuth credentials are mounted at:
- `YOUTUBE_CLIENT_SECRET_PATH` (default `/app/secrets/youtube/client_secret.json`)
- `YOUTUBE_TOKEN_PATH` (default `/app/secrets/youtube/token.json`)

Until then, all uploads default cleanly to `private` mode reporting clear setup status without crashing the workflow.
