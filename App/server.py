"""Gateway/health server for the App container; interactive CLI runs via `python App/jinvexa/app.py`."""

import os
import sys
from pathlib import Path

import requests
from fastapi import FastAPI

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from App.vault_client import vault_client

vault_client.wait_until_ready(max_wait_seconds=30)

app = FastAPI(title="Platform App Gateway", version="1.0.0")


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
    return {
        "status": "ok",
        "service": "app",
        "vault_healthy": vault_client.is_healthy(),
        "products": ["jinvexa"],
        "dependencies": {
            "files": _probe(files_url),
            "connectors": _probe(conn_url),
            "agents": _probe(agents_url),
        },
    }
