"""ARQ worker for durable, restart-recoverable course generation."""

import json
import os
import uuid
import asyncio
from typing import Any

import httpx
from arq.connections import RedisSettings


def _redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://redis:6379/0"))


async def generate_course_job(ctx: dict[str, Any], session_id: str, target_weeks: int) -> dict[str, Any]:
    redis = ctx["redis"]
    state_key = f"course-generation:{session_id}"
    raw = await redis.get(state_key)
    state = json.loads(raw) if raw else {"session_id": session_id}
    state.update(status="running", progress=5)
    await redis.set(state_key, json.dumps(state), ex=86400)

    agents_root = os.getenv("AGENTS_SERVICE_URL", "http://agents:8001").rstrip("/")
    graphs_root = os.getenv("GRAPHS_SERVICE_URL", "http://graphs:8080").rstrip("/")
    connectors_root = os.getenv("CONNECTORS_SERVICE_URL", "http://connectors:8002").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=10)) as client:
            response = await client.post(
                f"{agents_root}/jinvexa/teaching/generate",
                json={"session_id": session_id, "target_weeks": target_weeks},
            )
            response.raise_for_status()
            result = response.json()
            state.update(progress=90)
            await redis.set(state_key, json.dumps(state), ex=86400)

            async def trigger(dag_id: str, payload: dict[str, Any]) -> dict[str, Any]:
                try:
                    resp = await client.post(
                        f"{graphs_root}/api/v1/dags/{dag_id}/dagRuns",
                        auth=(os.getenv("AIRFLOW_ADMIN_USER", "airflow"), os.getenv("AIRFLOW_ADMIN_PASS", "jinvexa-graphs-internal")),
                        json={"dag_run_id": f"course_{session_id}_{uuid.uuid4().hex[:8]}", "conf": payload},
                    )
                    resp.raise_for_status()
                    return {"status": "triggered"}
                except (httpx.HTTPError, ValueError) as exc:
                    return {"status": "unavailable", "error": str(exc)}

            result["quality_check_dag"] = await trigger("course_quality_check", {"session_id": session_id})
            result["image_pipeline_dag"] = await trigger("course_image_pipeline", {"session_id": session_id})
            state.update(status="completed", progress=100, result=result)
            await redis.set(state_key, json.dumps(state), ex=86400)
            return result
    except asyncio.CancelledError:
        state.update(status="cancelled")
        await redis.set(state_key, json.dumps(state), ex=86400)
        raise
    except Exception as exc:
        current_try = int(ctx.get("job_try", 1))
        state.update(status="retrying" if current_try < 3 else "failed", error=str(exc))
        await redis.set(state_key, json.dumps(state), ex=86400)
        raise


class WorkerSettings:
    functions = [generate_course_job]
    redis_settings = _redis_settings()
    max_jobs = 2
    job_timeout = 1200
    keep_result = 86400
    retry_jobs = True
    max_tries = 3
