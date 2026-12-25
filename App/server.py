"""Gateway/BFF FastAPI server for the App container; mounts product routers and serves /health."""

import os
import sys
from pathlib import Path

import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from App.vault_client import vault_client
from App.jinvexa.security import get_cors_origins
from App.jinvexa.clients import close_shared_async_client
from App.jinvexa.course_jobs import close_course_redis_pool
from App.jinvexa.router import router as jinvexa_router
from App.jinvexa.org_router import router as jinvexa_org_router
from App.jinvexa.youtube_admin_router import router as jinvexa_youtube_router

vault_client.wait_until_ready(max_wait_seconds=30)

app = FastAPI(
    title="Jinvexa Platform App BFF API",
    description="Web-facing FastAPI Backend-for-Frontend gateway fronting Agents, Connectors, FILES, and Vault.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(jinvexa_router)
app.include_router(jinvexa_org_router)
app.include_router(jinvexa_youtube_router)


@app.on_event("shutdown")
async def close_http_pool():
    await close_shared_async_client()
    await close_course_redis_pool()


def _probe(url: str) -> dict:
    try:
        r = requests.get(f"{url.rstrip('/')}/health", timeout=3)
        return {"reachable": r.status_code == 200, "detail": r.json() if r.status_code == 200 else r.text}
    except Exception as exc:
        return {"reachable": False, "error": str(exc)}


@app.get("/health")
def health():
    services = vault_client.get_secret("jinvexa/services")
    files_url = services.get("FILES_SERVICE_URL") or os.environ.get("FILES_SERVICE_URL") or "http://files:8003"
    conn_url = services.get("CONNECTORS_SERVICE_URL") or os.environ.get("CONNECTORS_SERVICE_URL") or "http://connectors:8002"
    agents_url = services.get("AGENTS_SERVICE_URL") or os.environ.get("AGENTS_SERVICE_URL") or "http://agents:8001"
    vectors_url = services.get("VECTORS_SERVICE_URL") or os.environ.get("VECTORS_SERVICE_URL") or "http://vectors:8004"
    return {
        "status": "ok",
        "service": "app",
        "vault_healthy": vault_client.is_healthy(),
        "products": ["jinvexa"],
        "dependencies": {
            "files": _probe(files_url),
            "connectors": _probe(conn_url),
            "agents": _probe(agents_url),
            "vectors": _probe(vectors_url),
        },
    }
