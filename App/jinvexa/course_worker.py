"""ARQ worker for durable, restart-recoverable course generation."""

import asyncio
import json
import logging
import os
from typing import Any, Optional

import httpx
from arq.connections import RedisSettings

from App.jinvexa.graphs_client import graphs_client

logger = logging.getLogger("App.jinvexa.course_worker")


def _redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://redis:6379/0"))


async def generate_course_job(
    ctx: dict[str, Any],
    session_id: str,
    target_weeks: int,
    curated_id: Optional[str] = None,
    topic: Optional[str] = None,
    triggered_by: Optional[str] = None,
) -> dict[str, Any]:
    redis = ctx["redis"]
    state_key = f"course-generation:{session_id}"
    raw = await redis.get(state_key)
    state = json.loads(raw) if raw else {"session_id": session_id}
    state.update(status="running", progress=5)
    await redis.set(state_key, json.dumps(state), ex=86400)

    agents_root = os.getenv("AGENTS_SERVICE_URL", "http://agents:8001").rstrip("/")
    actor = triggered_by or f"course_generate:{state.get('user_id', 'unknown')}"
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

            quality_conf: dict[str, Any] = {
                "session_id": session_id,
                "curated_id": curated_id,
                "triggered_by": actor,
            }
            image_conf: dict[str, Any] = {
                "session_id": session_id,
                "topic": topic,
                "triggered_by": actor,
            }

            result["quality_check_dag"] = await asyncio.to_thread(
                graphs_client.trigger_dag,
                "course_quality_check",
                quality_conf,
            )
            result["image_pipeline_dag"] = await asyncio.to_thread(
                graphs_client.trigger_dag,
                "course_image_pipeline",
                image_conf,
            )
            state.update(status="completed", progress=100, result=result)
            await redis.set(state_key, json.dumps(state), ex=86400)
            return result
    except asyncio.CancelledError:
        state.update(status="cancelled")
        await redis.set(state_key, json.dumps(state), ex=86400)
        raise
    except Exception as exc:
        logger.warning("Course generation job failed for session %s: %s", session_id, exc)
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
