"""Generic multi-product AI Agents server (Agents/agents.py) mounting product routers like Agents/jinvexa."""

import logging
import sys
from pathlib import Path

from fastapi import FastAPI

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

logging.getLogger("httpx").setLevel(logging.WARNING)

from Agents.vault_client import vault_client

vault_client.wait_until_ready(max_wait_seconds=30)

from Agents.jinvexa.router import router as jinvexa_router

app = FastAPI(title="Platform AI Agents Service", version="1.0.0")
app.include_router(jinvexa_router)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "agents",
        "vault_healthy": vault_client.is_healthy(),
        "products": ["jinvexa"],
    }
