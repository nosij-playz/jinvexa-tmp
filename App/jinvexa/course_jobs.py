"""Redis-backed course-generation queue helpers used by the API."""

import asyncio
import json
import os
import uuid
from typing import Any, Optional

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.jobs import Job

_redis_pool: Optional[ArqRedis] = None
_redis_pool_lock = asyncio.Lock()


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://redis:6379/0"))


async def _get_redis_pool() -> ArqRedis:
    global _redis_pool
    if _redis_pool is not None:
        return _redis_pool
    async with _redis_pool_lock:
        if _redis_pool is None:
            _redis_pool = await create_pool(redis_settings())
    return _redis_pool


async def close_course_redis_pool() -> None:
    global _redis_pool
    async with _redis_pool_lock:
        if _redis_pool is not None:
            await _redis_pool.close()
            _redis_pool = None


async def enqueue_course(
    session_id: str,
    user_id: str,
    target_weeks: int,
    curated_id: Optional[str] = None,
    topic: Optional[str] = None,
    triggered_by: Optional[str] = None,
) -> dict[str, Any]:
    redis = await _get_redis_pool()
    key = f"course-generation:{session_id}"
    existing = await redis.get(key)
    if existing:
        current = json.loads(existing)
        if current.get("status") in {"queued", "running", "retrying"} and current.get("user_id") == str(user_id):
            return current

    job_id = f"course-{session_id}-{uuid.uuid4().hex[:12]}"
    payload = {"job_id": job_id, "session_id": session_id, "user_id": str(user_id), "status": "queued", "progress": 0}
    await redis.set(key, json.dumps(payload), ex=86400)
    job = await redis.enqueue_job(
        "generate_course_job",
        session_id,
        target_weeks,
        curated_id=curated_id,
        topic=topic,
        triggered_by=triggered_by or f"course_generate:{user_id}",
        _job_id=job_id,
    )
    if job is None:
        payload["status"] = "running"
        await redis.set(key, json.dumps(payload), ex=86400)
    return payload


async def get_course_job(session_id: str, user_id: str) -> dict[str, Any] | None:
    redis = await _get_redis_pool()
    value = await redis.get(f"course-generation:{session_id}")
    if not value:
        return None
    payload = json.loads(value)
    if payload.get("user_id") != str(user_id):
        return None
    return payload


async def cancel_course(session_id: str, user_id: str) -> dict[str, Any] | None:
    redis = await _get_redis_pool()
    key = f"course-generation:{session_id}"
    value = await redis.get(key)
    if not value:
        return None
    payload = json.loads(value)
    if payload.get("user_id") != str(user_id):
        return None
    if payload.get("status") in {"queued", "running", "retrying"}:
        await Job(payload["job_id"], redis).abort()
        payload.update(status="cancelled", progress=0)
        await redis.set(key, json.dumps(payload), ex=86400)
    return payload
