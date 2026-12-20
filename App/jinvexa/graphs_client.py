"""Client for triggering and inspecting Apache Airflow DAGs in the Graphs container."""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger("App.jinvexa.graphs")

GRAPHS_URL = os.environ.get("GRAPHS_URL", "http://graphs:8080").rstrip("/")
GRAPHS_USER = os.environ.get("AIRFLOW_ADMIN_USER", "airflow")
GRAPHS_PASS = os.environ.get("AIRFLOW_ADMIN_PASS", "jinvexa-graphs-internal")


class GraphsClient:
    def __init__(self, base_url: str = GRAPHS_URL) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth = (GRAPHS_USER, GRAPHS_PASS)

    def health(self) -> Dict[str, Any]:
        try:
            r = requests.get(f"{self.base_url}/health", timeout=4)
            if r.status_code == 200:
                return {"reachable": True, **r.json()}
            return {"reachable": False, "status_code": r.status_code}
        except Exception as exc:
            return {"reachable": False, "error": str(exc)}

    def list_dags(self) -> Dict[str, Any]:
        try:
            r = requests.get(f"{self.base_url}/api/v1/dags", auth=self.auth, timeout=6)
            if r.status_code == 200:
                return {"reachable": True, "dags": r.json().get("dags", [])}
            return {"reachable": False, "status_code": r.status_code, "dags": []}
        except Exception as exc:
            return {"reachable": False, "error": str(exc), "dags": []}

    def trigger_dag(self, dag_id: str, conf: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Trigger an Airflow DAG run via REST API (non-blocking)."""
        run_id = f"jinvexa_{dag_id}_{uuid.uuid4().hex[:8]}"
        payload = {"dag_run_id": run_id, "conf": conf or {}}
        try:
            r = requests.post(
                f"{self.base_url}/api/v1/dags/{dag_id}/dagRuns",
                json=payload,
                auth=self.auth,
                timeout=8,
            )
            if r.status_code in (200, 201):
                data = r.json()
                return {
                    "triggered": True,
                    "dag_id": dag_id,
                    "dag_run_id": data.get("dag_run_id", run_id),
                    "state": data.get("state", "queued"),
                }
            logger.warning("Airflow trigger %s returned %s: %s", dag_id, r.status_code, r.text[:200])
            return {
                "triggered": False,
                "dag_id": dag_id,
                "status_code": r.status_code,
                "detail": r.text[:200],
            }
        except Exception as exc:
            logger.warning("Airflow unreachable when triggering %s: %s", dag_id, exc)
            return {"triggered": False, "dag_id": dag_id, "error": str(exc)}


graphs_client = GraphsClient()
