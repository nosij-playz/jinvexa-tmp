"""Generic multi-product Connectors & Backend server (mounts product folders like Connectors/jinvexa)."""

import sys
from pathlib import Path

from fastapi import FastAPI

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from Connectors.vault_client import vault_client

vault_client.wait_until_ready(max_wait_seconds=30)

from Connectors.jinvexa.router import router as jinvexa_router
from Connectors.jinvexa.org_router import router as jinvexa_org_router
from Connectors.jinvexa.youtube_router import router as jinvexa_youtube_router
from Connectors.media_worker import router as media_router
from Connectors.jinvexa.db_config import postgres_db

app = FastAPI(title="Platform Connectors & Backend Service", version="1.0.0")
app.include_router(jinvexa_router)
app.include_router(jinvexa_org_router)
app.include_router(jinvexa_youtube_router)
app.include_router(media_router)


@app.on_event("shutdown")
def close_database_pool():
    postgres_db.close()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "connectors",
        "vault_healthy": vault_client.is_healthy(),
        "products": ["jinvexa"],
    }
