"""Redis-backed course-generation queue helpers used by the API."""

import json
import os
import uuid
from typing import Any

from arq import create_pool
from arq.jobs import Job
from arq.connections import RedisSettings


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://redis:6379/0"))


async def enqueue_course(session_id: str, user_id: str, target_weeks: int) -> dict[str, Any]:
    redis = await create_pool(redis_settings())
    try:
        key = f"course-generation:{session_id}"
        existing = await redis.get(key)
        if existing:
            current = json.loads(existing)
            if current.get("status") in {"queued", "running", "retrying"} and current.get("user_id") == str(user_id):
                return current

        job_id = f"course-{session_id}-{uuid.uuid4().hex[:12]}"
        payload = {"job_id": job_id, "session_id": session_id, "user_id": str(user_id), "status": "queued", "progress": 0}
        await redis.set(key, json.dumps(payload), ex=86400)
        job = await redis.enqueue_job("generate_course_job", session_id, target_weeks, _job_id=job_id)
        if job is None:
            payload["status"] = "running"
            await redis.set(key, json.dumps(payload), ex=86400)
        return payload
    finally:
        await redis.close()


async def get_course_job(session_id: str, user_id: str) -> dict[str, Any] | None:
    redis = await create_pool(redis_settings())
    try:
        value = await redis.get(f"course-generation:{session_id}")
        if not value:
            return None
        payload = json.loads(value)
        if payload.get("user_id") != str(user_id):
            return None
        return payload
    finally:
        await redis.close()


async def cancel_course(session_id: str, user_id: str) -> dict[str, Any] | None:
    redis = await create_pool(redis_settings())
    try:
        key = f"course-generation:{session_id}"
        value = await redis.get(key)
        if not value:
            return None
        payload = json.loads(value)
        if payload.get("user_id") != str(user_id):
            return None
        if payload.get("status") in {"queued", "running"}:
            await Job(payload["job_id"], redis).abort()
            payload.update(status="cancelled", progress=0)
            await redis.set(key, json.dumps(payload), ex=86400)
        return payload
    finally:
        await redis.close()
