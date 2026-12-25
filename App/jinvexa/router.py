"""FastAPI BFF router for the Jinvexa web GUI and API clients mounted at /api/v1/jinvexa."""

from dataclasses import asdict
import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import requests
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from App.jinvexa.clients import (
    AgentsClient,
    AuthClient,
    BackendClient,
    FilesProxyClient,
    UserProfile,
)
from App.jinvexa.graphs_client import graphs_client
from App.jinvexa.course_jobs import cancel_course, enqueue_course, get_course_job
from App.jinvexa.security import (
    check_login_rate_limit,
    clear_login_failures,
    create_access_token,
    get_admin_user,
    get_any_admin_user,
    get_client_ip,
    get_current_user,
    record_login_failure,
    verify_platform_admin,
)

CONNECTORS_BASE = "http://connectors:8002/jinvexa"
VECTORS_BASE = "http://vectors:8004/jinvexa"

router = APIRouter(prefix="/api/v1/jinvexa", tags=["jinvexa"])


async def _load_manifests(backend: BackendClient, session_ids: List[str], limit: int = 8) -> Dict[str, Dict[str, Any]]:
    """Fetch manifests concurrently with a small cap while preserving result mapping."""
    semaphore = asyncio.Semaphore(limit)

    async def load(session_id: str) -> tuple[str, Dict[str, Any]]:
        async with semaphore:
            manifest = await _run_sync(backend.get_manifest, session_id)
            return session_id, manifest if isinstance(manifest, dict) else {}

    return dict(await asyncio.gather(*(load(session_id) for session_id in session_ids)))


def _auth_client() -> AuthClient:
    return AuthClient(product="jinvexa")


def _backend_client() -> BackendClient:
    return BackendClient(product="jinvexa")


def _agents_client() -> AgentsClient:
    return AgentsClient(product="jinvexa")


def _files_client() -> FilesProxyClient:
    return FilesProxyClient(product="jinvexa")


def _translate_upstream_error(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        detail = exc.response.text
        try:
            detail = exc.response.json().get("detail", detail)
        except Exception:
            pass
        return HTTPException(status_code=code, detail=str(detail))
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        code = exc.response.status_code
        detail = exc.response.text
        try:
            detail = exc.response.json().get("detail", detail)
        except Exception:
            pass
        return HTTPException(status_code=code, detail=str(detail))
    if isinstance(exc, (httpx.RequestError, requests.RequestException)):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"Upstream service unavailable: {exc}")
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))


async def _run_sync(fn, *args, **kwargs):
    try:
        return await run_in_threadpool(fn, *args, **kwargs)
    except Exception as exc:
        raise _translate_upstream_error(exc) from exc


async def _run_async(coro):
    try:
        return await coro
    except Exception as exc:
        raise _translate_upstream_error(exc) from exc


def _require_owned_session(
    backend: BackendClient,
    session_id: str,
    user_id: str,
    allow_catalog: bool = False,
):
    session = backend.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    is_catalog = session_id.startswith("catalog_") or bool(
        isinstance(session.metadata, dict) and session.metadata.get("is_free_catalog")
    )
    if allow_catalog and is_catalog:
        return session
    if str(session.user_id) != str(user_id):
        raise HTTPException(status_code=403, detail="Access denied for this session")
    return session


# ==================== SCHEMAS ====================

class AuthCredentialsRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1, max_length=200)


class ProfileUpdateRequest(BaseModel):
    known_concepts: Optional[Dict[str, Dict[str, Any]]] = None
    goals: Optional[List[str]] = None
    preferred_depth: Optional[str] = None
    preferred_language: Optional[str] = None
    learning_pace: Optional[str] = None


class GoalStartRequest(BaseModel):
    goal: str = Field(..., min_length=2)


class ReferenceStartRequest(BaseModel):
    source: str = Field(..., min_length=2)


class DiscoveryAnswerRequest(BaseModel):
    session_id: str
    answer: str
    question_index: int = 0


class DiscoveryContinueRequest(BaseModel):
    session_id: str
    message: str


class AssignmentSubmitRequest(BaseModel):
    user_answers: Dict[str, Any]


class MentoringChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    mode: str = "session"
    session_id: Optional[str] = None
    conversation_id: Optional[str] = None


class ModelSelectRequest(BaseModel):
    model_name: str


# ==================== AUTH & PROFILE ====================

@router.post("/auth/login")
async def login(req: AuthCredentialsRequest, request: Request):
    client_ip = get_client_ip(request)
    check_login_rate_limit("learner", client_ip, req.username)
    auth = _auth_client()
    user_id = await _run_sync(auth.authenticate, req.username, req.password)
    if user_id:
        clear_login_failures("learner", client_ip, req.username)
        token = create_access_token(user_id=user_id, username=req.username, role="learner")
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {"user_id": str(user_id), "username": req.username, "role": "learner", "org_id": None},
        }
    # Unified learner login: also check organisation learner memberships
    def _org_learner_auth():
        r = requests.post(
            f"{CONNECTORS_BASE}/org/auth/authenticate",
            json={"username": req.username, "password": req.password, "allowed_roles": ["learner"]},
            timeout=10,
        )
        return r.json() if r.status_code == 200 else None

    member = await _run_sync(_org_learner_auth)
    if not member:
        record_login_failure("learner", client_ip, req.username)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    clear_login_failures("learner", client_ip, req.username)
    token = create_access_token(
        user_id=member["user_id"],
        username=member["username"],
        role="learner",
        extra_claims={
            "org_id": member["org_id"],
            "org_name": member.get("org_name", ""),
            "org_logo_url": member.get("org_logo_url", ""),
            "membership_id": member["id"],
            "category": member.get("category", "employee"),
        },
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": member["user_id"],
            "username": member["username"],
            "role": "learner",
            "org_id": member["org_id"],
            "org_name": member.get("org_name", ""),
            "org_logo_url": member.get("org_logo_url", ""),
            "membership_id": member["id"],
            "category": member.get("category", "employee"),
        },
    }


@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
async def register(req: AuthCredentialsRequest):
    auth = _auth_client()
    backend = _backend_client()
    user_id = await _run_sync(auth.add_user, req.username, req.password)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")

    profile = UserProfile(user_id=str(user_id))
    await _run_sync(backend.save_profile, profile)
    token = create_access_token(user_id=user_id, username=req.username)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"user_id": str(user_id), "username": req.username},
    }


@router.get("/auth/me")
async def get_me(current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    uid = current_user["user_id"]
    profile = await _run_sync(backend.load_profile, uid)
    if not profile:
        profile = UserProfile(user_id=uid)
        await _run_sync(backend.save_profile, profile)
    stats = await _run_sync(backend.get_user_stats, uid)
    user_payload = dict(current_user)
    if user_payload.get("org_id"):
        def _fetch_org_brand():
            r = requests.get(f"{CONNECTORS_BASE}/org/organisations/{user_payload['org_id']}", timeout=5)
            return r.json() if r.status_code == 200 else None
        try:
            org = await _run_sync(_fetch_org_brand)
            if org:
                user_payload["org_name"] = org.get("name") or user_payload.get("org_name") or ""
                user_payload["org_logo_url"] = org.get("logo_url") or ""
        except Exception:
            pass
    return {
        "user": user_payload,
        "profile": profile.to_dict(),
        "stats": stats,
    }


@router.get("/profile")
async def get_profile(current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    uid = current_user["user_id"]
    profile = await _run_sync(backend.load_profile, uid)
    if not profile:
        profile = UserProfile(user_id=uid)
        await _run_sync(backend.save_profile, profile)
    return {"profile": profile.to_dict()}


@router.put("/profile")
async def update_profile(req: ProfileUpdateRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    uid = current_user["user_id"]
    profile = await _run_sync(backend.load_profile, uid) or UserProfile(user_id=uid)
    if req.known_concepts is not None:
        profile.known_concepts = req.known_concepts
    if req.goals is not None:
        profile.goals = req.goals
    if req.preferred_depth is not None:
        profile.preferred_depth = req.preferred_depth
    if req.preferred_language is not None:
        profile.preferred_language = req.preferred_language
    if req.learning_pace is not None:
        profile.learning_pace = req.learning_pace
    await _run_sync(backend.save_profile, profile)
    return {"profile": profile.to_dict()}


@router.get("/stats")
async def get_stats(current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    uid = current_user["user_id"]
    stats = await _run_sync(backend.get_user_stats, uid)
    progress = await _run_async(agents.get_user_progress(uid))
    return {"stats": stats, "progress": progress}


# ==================== DISCOVERY & SESSIONS ====================

@router.post("/discovery/goal/start")
async def discovery_goal_start(req: GoalStartRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    uid = current_user["user_id"]
    if not await _run_sync(backend.load_profile, uid):
        await _run_sync(backend.save_profile, UserProfile(user_id=uid))
    return await _run_async(agents.start_goal_conversation(user_id=uid, goal_statement=req.goal))


@router.post("/discovery/upload")
async def discovery_upload(
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    info = await _run_sync(
        backend.upload_source_bytes,
        file.filename or "upload.bin",
        raw,
        file.content_type or "application/octet-stream",
    )
    return {
        "file_id": info["file_id"],
        "source": f"file://{info['file_id']}",
        "filename": info.get("filename"),
        "size": info.get("size"),
    }


@router.post("/discovery/reference/start")
async def discovery_reference_start(
    req: ReferenceStartRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    agents = _agents_client()
    uid = current_user["user_id"]
    if not await _run_sync(backend.load_profile, uid):
        await _run_sync(backend.save_profile, UserProfile(user_id=uid))
    extracted = await _run_sync(backend.extract, req.source)
    started = await _run_async(agents.start_reference_conversation(user_id=uid, source=req.source))
    return {
        **started,
        "extracted_type": extracted.get("type", "unknown"),
        "extracted_chars": len((extracted.get("data") or {}).get("content", "")),
    }


@router.post("/discovery/answer")
async def discovery_answer(req: DiscoveryAnswerRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    await _run_sync(_require_owned_session, backend, req.session_id, current_user["user_id"])
    return await _run_async(agents.process_answer(req.session_id, req.answer, req.question_index))


@router.post("/discovery/continue")
async def discovery_continue(req: DiscoveryContinueRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    await _run_sync(_require_owned_session, backend, req.session_id, current_user["user_id"])
    return await _run_async(agents.continue_conversation(req.session_id, req.message))


@router.get("/sessions")
async def list_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    sessions = await _run_sync(backend.get_user_sessions, current_user["user_id"], limit)
    return {"sessions": [asdict(s) for s in sessions]}


@router.get("/sessions/{session_id}")
async def get_session_detail(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    session = await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    manifest = await _run_sync(backend.get_manifest, session_id)
    return {"session": asdict(session), "manifest": manifest}


# ==================== COURSES, CLASSROOM & MEDIA ====================

def _compute_exact_duration(watch_order: List[Dict[str, Any]], plan: Dict[str, Any], meta: Optional[Dict[str, Any]] = None) -> tuple[int, float]:
    """Return (total_duration_minutes, estimated_time_hours) from actual lessons or realistic planned scope."""
    if watch_order:
        total_min = 0.0
        for item in watch_order:
            vid_sec = item.get("video_duration_seconds")
            aud_sec = item.get("audio_duration_seconds")
            dur_min = item.get("duration_minutes")
            ctype = (item.get("content_type") or "").lower()
            if isinstance(vid_sec, (int, float)) and vid_sec > 0:
                total_min += vid_sec / 60.0
            elif isinstance(aud_sec, (int, float)) and aud_sec > 0:
                total_min += aud_sec / 60.0
            elif isinstance(dur_min, (int, float)) and dur_min > 0:
                total_min += float(dur_min)
            elif ctype == "video" or item.get("video_file"):
                total_min += 8.0
            elif ctype in ("audio", "male_voice", "female_voice") or item.get("audio_file"):
                total_min += 6.0
            else:
                total_min += 5.0
        minutes = max(1, int(round(total_min)))
        hours = round(minutes / 60.0, 1)
        return minutes, hours

    # Not generated yet: use target_weeks from chat (or cap raw plan hours to avoid inflated graph sums like 472h)
    raw_hours = plan.get("estimated_time_hours") or 0
    weeks = (meta or {}).get("target_weeks") or plan.get("target_weeks")
    if weeks:
        w = max(1, min(16, int(weeks)))
        planned_lessons = 6 if w <= 2 else (8 if w <= 4 else (12 if w <= 8 else 16))
        minutes = planned_lessons * 12
        return minutes, round(minutes / 60.0, 1)
    if isinstance(raw_hours, (int, float)) and 0 < raw_hours <= 40:
        minutes = int(round(raw_hours * 60))
        return minutes, round(raw_hours, 1)
    # Fallback cap for legacy sessions whose learning_plan summed raw knowledge-graph concepts
    phases = len(plan.get("roadmap") or [])
    planned_lessons = max(6, min(16, phases if phases else 8))
    minutes = planned_lessons * 12
    return minutes, round(minutes / 60.0, 1)


@router.get("/catalog")
async def list_free_catalog(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Return shared Free-to-Start Coursera-style catalog courses available to all learners."""
    backend = _backend_client()
    # Catalog courses are owned by system/admin user_id="1" with session_id prefix "catalog_"
    sessions = await _run_sync(backend.get_user_sessions, "1", 200)
    catalog_sessions = [
        s for s in sessions
        if s.session_id.startswith("catalog_") or (isinstance(s.metadata, dict) and s.metadata.get("is_free_catalog"))
    ]
    manifests = await _load_manifests(backend, [s.session_id for s in catalog_sessions])
    catalog: List[Dict[str, Any]] = []
    for s in catalog_sessions:
        meta = s.metadata if isinstance(s.metadata, dict) else {}
        manifest = manifests.get(s.session_id, {})
        watch_order = manifest.get("watch_order", []) if isinstance(manifest, dict) else []
        plan = s.learning_plan or {}
        audio_count = sum(1 for item in watch_order if item.get("audio_file"))
        video_count = sum(1 for item in watch_order if item.get("video_file"))
        total_minutes, exact_hours = _compute_exact_duration(watch_order, plan, meta)
        cover_file = meta.get("cover_image") or ""
        cover_image_url = f"/api/v1/jinvexa/media/images/{Path(cover_file).name}" if cover_file else None
        catalog.append({
            "session_id": s.session_id,
            "course_slug": meta.get("course_slug") or s.session_id.replace("catalog_", "", 1),
            "mode": s.mode,
            "main_topic": manifest.get("main_topic") or plan.get("main_topic") or "Untitled Course",
            "category": meta.get("category", "General"),
            "level": meta.get("level", "beginner"),
            "tags": meta.get("tags", []),
            "is_free_catalog": True,
            "goal": plan.get("goal", ""),
            "estimated_time_hours": exact_hours,
            "total_duration_minutes": total_minutes,
            "phase_count": len(plan.get("roadmap", [])),
            "has_plan": True,
            "has_course": len(watch_order) > 0,
            "total_lessons": len(watch_order),
            "audio_lesson_count": audio_count,
            "video_lesson_count": video_count,
            "cover_image_url": cover_image_url,
            "is_expired": bool(meta.get("is_expired", False)),
            "course_status": meta.get("course_status") or ("expired" if meta.get("is_expired") else "active"),
            "expired_date": meta.get("expired_date"),
            "curated_id": meta.get("curated_id"),
            "quality_check": meta.get("quality_check"),
            "created_at": s.created_at,
            "last_accessed": s.last_accessed,
        })
    return {"courses": catalog}


@router.get("/courses")
async def list_courses(current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    uid = current_user["user_id"]
    sessions = await _run_sync(backend.get_user_sessions, uid, 50)
    course_sessions = [
        s for s in sessions
        if not (s.session_id.startswith("catalog_") or (isinstance(s.metadata, dict) and s.metadata.get("is_free_catalog")))
    ]
    manifests = await _load_manifests(backend, [s.session_id for s in course_sessions])
    courses: List[Dict[str, Any]] = []
    for s in course_sessions:
        manifest = manifests.get(s.session_id, {})
        watch_order = manifest.get("watch_order", []) if isinstance(manifest, dict) else []
        video_count = sum(1 for item in watch_order if item.get("video_file"))
        plan = s.learning_plan or {}
        concepts = s.concepts or {}
        meta = s.metadata if isinstance(s.metadata, dict) else {}
        total_minutes, exact_hours = _compute_exact_duration(watch_order, plan, meta)
        cover_file = meta.get("cover_image") or ""
        cover_image_url = f"/api/v1/jinvexa/media/images/{Path(cover_file).name}" if cover_file else None
        courses.append({
            "session_id": s.session_id,
            "mode": s.mode,
            "main_topic": (
                manifest.get("main_topic")
                or plan.get("main_topic")
                or concepts.get("main_topic")
                or "Untitled Learning Path"
            ),
            "goal": plan.get("goal", ""),
            "estimated_time_hours": exact_hours,
            "total_duration_minutes": total_minutes,
            "phase_count": len(plan.get("roadmap", [])),
            "has_plan": bool(s.learning_plan),
            "has_course": len(watch_order) > 0,
            "total_lessons": len(watch_order),
            "video_lesson_count": video_count,
            "cover_image_url": cover_image_url,
            "is_expired": bool(meta.get("is_expired", False)),
            "course_status": meta.get("course_status") or ("expired" if meta.get("is_expired") else "active"),
            "expired_date": meta.get("expired_date"),
            "curated_id": meta.get("curated_id"),
            "quality_check": meta.get("quality_check"),
            "created_at": s.created_at,
            "last_accessed": s.last_accessed,
        })
    return {"courses": courses}


class CourseGenerateBody(BaseModel):
    target_weeks: Optional[int] = None


@router.post("/courses/{session_id}/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_course(
    session_id: str,
    body: Optional[CourseGenerateBody] = None,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    session = await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    meta = session.metadata if isinstance(session.metadata, dict) else {}
    plan = session.learning_plan if isinstance(session.learning_plan, dict) else {}
    raw_weeks = (
        body.target_weeks
        if (body and body.target_weeks is not None)
        else (meta.get("target_weeks") or plan.get("target_weeks") or 4)
    )
    weeks = max(1, min(16, int(raw_weeks)))
    job = await enqueue_course(
        session_id,
        current_user["user_id"],
        weeks,
        curated_id=meta.get("curated_id"),
        topic=plan.get("main_topic"),
        triggered_by=f"course_generate:{current_user['user_id']}",
    )
    return {"job_id": job["job_id"], "session_id": session_id, "status": job["status"], "progress": job.get("progress", 0)}


@router.get("/courses/{session_id}/status")
async def get_course_status(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    job = await get_course_job(session_id, current_user["user_id"])
    if job:
        return job
    return {"session_id": session_id, "status": "idle", "progress": 0}


@router.post("/courses/{session_id}/generate/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_course_generation(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    session = await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    meta = session.metadata if isinstance(session.metadata, dict) else {}
    plan = session.learning_plan if isinstance(session.learning_plan, dict) else {}
    weeks = max(1, min(16, int(meta.get("target_weeks") or plan.get("target_weeks") or 4)))
    return await enqueue_course(
        session_id,
        current_user["user_id"],
        weeks,
        curated_id=meta.get("curated_id"),
        topic=plan.get("main_topic"),
        triggered_by=f"course_retry:{current_user['user_id']}",
    )


@router.post("/courses/{session_id}/generate/cancel")
async def cancel_course_generation(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    await _run_sync(_require_owned_session, _backend_client(), session_id, current_user["user_id"])
    job = await cancel_course(session_id, current_user["user_id"])
    if not job:
        raise HTTPException(status_code=404, detail="No course generation job was found")
    return job


@router.delete("/courses/{session_id}")
async def delete_course(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    """Delete a learner's own AI-generated course/session (blocks deleting shared catalog courses)."""
    backend = _backend_client()
    session = await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"], False)
    if session.session_id.startswith("catalog_") or (
        isinstance(session.metadata, dict) and session.metadata.get("is_free_catalog")
    ):
        raise HTTPException(status_code=403, detail="Shared catalog courses cannot be deleted")
    await _run_sync(backend.delete_session, session_id)
    return {"status": "deleted", "session_id": session_id}


@router.get("/courses/{session_id}/curriculum")
async def get_course_curriculum(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    session = await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"], True)
    manifest = await _run_sync(backend.get_manifest, session_id)
    lessons = []
    for idx, item in enumerate(manifest.get("watch_order", []) if isinstance(manifest, dict) else []):
        enriched = dict(item)
        enriched["index"] = idx
        audio_file = item.get("audio_file") or ""
        video_file = item.get("video_file") or ""
        # Old manifests may carry combined labels such as "Reading + Audio + Video".
        # Playback needs one canonical type based on assets that were actually stored.
        enriched["content_type"] = "video" if video_file else "audio" if audio_file else "text"
        enriched["has_audio"] = bool(audio_file)
        enriched["has_video"] = bool(video_file)
        enriched["audio_url"] = f"/api/v1/jinvexa/media/audio/{Path(audio_file).name}" if audio_file else None
        captions_file = item.get("captions_file") or ""
        poster_file = item.get("poster_file") or ""
        enriched["video_url"] = f"/api/v1/jinvexa/media/video/{Path(video_file).name}" if video_file else None
        enriched["captions_url"] = f"/api/v1/jinvexa/media/captions/{Path(captions_file).name}" if captions_file else None
        enriched["poster_url"] = f"/api/v1/jinvexa/media/images/{Path(poster_file).name}" if poster_file else None
        lessons.append(enriched)
    meta = session.metadata if isinstance(session.metadata, dict) else {}
    plan = session.learning_plan if isinstance(session.learning_plan, dict) else {}
    total_minutes, exact_hours = _compute_exact_duration(lessons, plan, meta)
    enriched_plan = dict(plan) if plan else None
    if enriched_plan is not None:
        enriched_plan["estimated_time_hours"] = exact_hours
        enriched_plan["total_duration_minutes"] = total_minutes
        if meta.get("target_weeks") and not enriched_plan.get("target_weeks"):
            enriched_plan["target_weeks"] = meta["target_weeks"]
    return {
        "session_id": session_id,
        "main_topic": (
            (manifest or {}).get("main_topic")
            or plan.get("main_topic")
            or (session.concepts or {}).get("main_topic")
            or "Course"
        ),
        "learning_plan": enriched_plan,
        "total_duration_minutes": total_minutes,
        "estimated_time_hours": exact_hours,
        "target_weeks": meta.get("target_weeks") or plan.get("target_weeks"),
        "knowledge_graph": session.knowledge_graph,
        "gap_analysis": session.gap_analysis,
        "concepts": session.concepts,
        "lessons": lessons,
        "is_free_catalog": bool(meta.get("is_free_catalog") or session.session_id.startswith("catalog_")),
        "is_expired": bool(isinstance(session.metadata, dict) and session.metadata.get("is_expired", False)),
        "expired_date": session.metadata.get("expired_date") if isinstance(session.metadata, dict) else None,
        "quality_check": session.metadata.get("quality_check") if isinstance(session.metadata, dict) else None,
    }


@router.get("/courses/{session_id}/lessons/content")
async def get_lesson_content(
    session_id: str,
    lesson_file: str = Query(..., min_length=1),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"], True)
    content = await _run_sync(backend.get_lesson_content, lesson_file)
    if not content:
        raise HTTPException(status_code=404, detail="Lesson content not found")
    return {"lesson_file": lesson_file, "content": content, "format": "markdown"}


@router.get("/media/images/{filename:path}")
async def stream_image(filename: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    files = _files_client()
    resp = await _run_sync(files.fetch_file, "images", filename)
    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="Image file not found")
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail="Failed to stream image from FILES")
    media_type = resp.headers.get("content-type") or (
        "image/svg+xml" if filename.lower().endswith(".svg") else "image/jpeg"
    )
    return Response(
        content=resp.content,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


def _stream_upstream_response(resp: requests.Response, media_type: str, headers: Dict[str, str], status_code: int = 200) -> StreamingResponse:
    def _iter_chunks():
        try:
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                if chunk:
                    yield chunk
        finally:
            resp.close()

    return StreamingResponse(
        _iter_chunks(),
        status_code=status_code,
        media_type=media_type,
        headers=headers,
    )


@router.get("/media/audio/{filename:path}")
async def stream_audio(filename: str, request: Request, current_user: Dict[str, Any] = Depends(get_current_user)):
    files = _files_client()
    resp = await _run_sync(files.fetch_file, "audio", filename, request.headers.get("range"), True)
    if resp.status_code == 404:
        resp.close()
        raise HTTPException(status_code=404, detail="Audio file not found")
    if resp.status_code >= 400:
        resp.close()
        raise HTTPException(status_code=resp.status_code, detail="Failed to stream audio from FILES")
    return _stream_upstream_response(
        resp,
        media_type=resp.headers.get("content-type", "audio/mpeg"),
        status_code=resp.status_code,
        headers=_media_cache_headers(resp),
    )


@router.get("/media/video/{filename:path}")
async def stream_video(filename: str, request: Request, current_user: Dict[str, Any] = Depends(get_current_user)):
    files = _files_client()
    resp = await _run_sync(files.fetch_file, "videos", filename, request.headers.get("range"), True)
    if resp.status_code == 404:
        resp.close()
        raise HTTPException(status_code=404, detail="Video chapter not found")
    if resp.status_code >= 400:
        resp.close()
        raise HTTPException(status_code=resp.status_code, detail="Failed to stream video from FILES")
    return _stream_upstream_response(
        resp,
        media_type="video/mp4",
        status_code=resp.status_code,
        headers=_media_cache_headers(resp),
    )


def _media_cache_headers(resp: requests.Response) -> Dict[str, str]:
    headers = {"Cache-Control": "private, max-age=3600"}
    if resp.status_code == 206 or resp.headers.get("accept-ranges"):
        headers["Accept-Ranges"] = resp.headers.get("accept-ranges", "bytes")
    if resp.headers.get("content-range"):
        headers["Content-Range"] = resp.headers["content-range"]
    if resp.headers.get("content-length"):
        headers["Content-Length"] = resp.headers["content-length"]
    if resp.headers.get("etag"):
        headers["ETag"] = resp.headers["etag"]
    return headers


@router.get("/media/captions/{filename:path}")
async def stream_captions(filename: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    files = _files_client()
    resp = await _run_sync(files.fetch_file, "captions", filename)
    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="Video captions not found")
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail="Failed to stream captions from FILES")
    return Response(
        content=resp.content,
        media_type="text/vtt; charset=utf-8",
        headers={"Cache-Control": "private, max-age=3600"},
    )


# ==================== ASSIGNMENTS, PROGRESS & CERTIFICATES ====================

@router.post("/courses/{session_id}/assignments/generate")
async def generate_assignment(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    uid = current_user["user_id"]
    await _run_sync(_require_owned_session, backend, session_id, uid)
    result = await _run_async(agents.generate_assignment(session_id, uid))
    if isinstance(result, dict) and "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get("/courses/{session_id}/assignments")
async def list_course_assignments(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"], True)
    return {"assignments": await _run_sync(backend.list_assignments, session_id)}


@router.get("/assignments/{assignment_id}")
async def get_assignment(assignment_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    assignment = await _run_sync(backend.get_assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")
    sid = assignment.get("session_id")
    if sid:
        await _run_sync(_require_owned_session, backend, sid, current_user["user_id"], True)
    return {"assignment": assignment}


@router.post("/assignments/{assignment_id}/submit")
async def submit_assignment(
    assignment_id: str,
    req: AssignmentSubmitRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    agents = _agents_client()
    uid = current_user["user_id"]
    assignment = await _run_sync(backend.get_assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")
    sid = assignment.get("session_id")
    if sid:
        await _run_sync(_require_owned_session, backend, sid, uid, True)
    eval_result = await _run_async(agents.evaluate_assignment(assignment_id, req.user_answers, uid))
    await _run_async(agents.save_progress_summary(uid))
    return eval_result


@router.get("/progress")
async def get_progress(current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    uid = current_user["user_id"]
    progress = await _run_async(agents.get_user_progress(uid))
    results = await _run_sync(backend.get_user_results, uid)
    return {"progress": progress, "results": results}


@router.get("/certificates")
async def get_certificates(current_user: Dict[str, Any] = Depends(get_current_user)):
    agents = _agents_client()
    return await _run_async(agents.get_certificate_eligibility(current_user["user_id"]))


# ==================== AI MENTOR COPILOT ====================

@router.post("/mentoring/chat")
async def mentoring_chat(req: MentoringChatRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    uid = current_user["user_id"]
    if req.session_id:
        await _run_sync(_require_owned_session, backend, req.session_id, uid, True)
    return await _run_async(
        agents.mentoring_chat(
            user_id=uid,
            message=req.message,
            conversation_id=req.conversation_id,
            session_id=req.session_id,
            mode=req.mode,
        )
    )


@router.get("/mentoring/conversations")
async def list_mentoring_conversations(current_user: Dict[str, Any] = Depends(get_current_user)):
    agents = _agents_client()
    return {"conversations": await _run_async(agents.list_mentoring_conversations(current_user["user_id"]))}


@router.get("/mentoring/conversations/{conversation_id}")
async def get_mentoring_conversation_detail(
    conversation_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    agents = _agents_client()
    info = await _run_async(agents.get_mentoring_conversation_info(conversation_id))
    if not info:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if str(info.get("user_id", "")) != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Access denied for this conversation")
    messages = await _run_sync(backend.get_mentoring_messages, conversation_id, limit)
    return {"info": info, "messages": messages}


# ==================== LLM MODELS & PROVIDERS ====================

@router.get("/models")
async def get_models(current_user: Dict[str, Any] = Depends(get_current_user)):
    agents = _agents_client()
    return await _run_async(agents.get_model_info())


@router.post("/models/select")
async def select_model(req: ModelSelectRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    agents = _agents_client()
    return await _run_async(agents.select_model(req.model_name))


# ==================== PLATFORM ADMIN & GRAPHS (AIRFLOW) ====================

@router.post("/admin/login")
async def admin_login(req: AuthCredentialsRequest, request: Request):
    client_ip = get_client_ip(request)
    check_login_rate_limit("admin", client_ip, req.username)
    # 1. Platform Admin (jinvexa-admin)
    if verify_platform_admin(req.username, req.password):
        clear_login_failures("admin", client_ip, req.username)
        token = create_access_token(
            user_id="platform-admin",
            username=req.username.strip(),
            role="admin",
            expires_hours=24,
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "admin": {
                "user_id": "platform-admin",
                "username": req.username.strip(),
                "role": "admin",
                "org_id": None,
                "org_name": None,
            },
        }

    # 2. Unified Admin Panel: Organisation Main Admin, Sub Admin & Org Viewer
    def _org_admin_auth():
        r = requests.post(
            f"{CONNECTORS_BASE}/org/auth/authenticate",
            json={
                "username": req.username,
                "password": req.password,
                "allowed_roles": ["org_main_admin", "org_sub_admin", "org_viewer"],
            },
            timeout=10,
        )
        return r.json() if r.status_code == 200 else None

    member = await _run_sync(_org_admin_auth)
    if not member:
        record_login_failure("admin", client_ip, req.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin credentials",
        )
    clear_login_failures("admin", client_ip, req.username)
    token = create_access_token(
        user_id=member["user_id"],
        username=member["username"],
        role=member["role"],
        expires_hours=24,
        extra_claims={
            "org_id": member["org_id"],
            "org_name": member.get("org_name", ""),
            "org_logo_url": member.get("org_logo_url", ""),
            "membership_id": member["id"],
            "scope_unit_ids": member.get("scope_unit_ids") or [],
            "scope_group_ids": member.get("scope_group_ids") or [],
        },
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "admin": {
            "user_id": member["user_id"],
            "username": member["username"],
            "role": member["role"],
            "org_id": member["org_id"],
            "org_name": member.get("org_name", ""),
            "org_logo_url": member.get("org_logo_url", ""),
            "membership_id": member["id"],
            "scope_unit_ids": member.get("scope_unit_ids") or [],
            "scope_group_ids": member.get("scope_group_ids") or [],
        },
    }


@router.get("/admin/me")
async def admin_me(current_admin: Dict[str, Any] = Depends(get_any_admin_user)):
    return {"admin": current_admin}


@router.get("/admin/curated")
async def admin_list_curated(include_archived: bool = False, current_user: Dict[str, Any] = Depends(get_admin_user)):
    def _fetch():
        r = requests.get(f"{CONNECTORS_BASE}/curated", params={"include_archived": include_archived}, timeout=15)
        r.raise_for_status()
        return r.json()
    return await _run_sync(_fetch)


@router.get("/admin/curated/{curated_id}")
async def admin_get_curated(curated_id: str, current_user: Dict[str, Any] = Depends(get_admin_user)):
    def _fetch():
        r = requests.get(f"{CONNECTORS_BASE}/curated/{curated_id}", timeout=15)
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Curated course not found")
        r.raise_for_status()
        return r.json()
    return await _run_sync(_fetch)


@router.get("/admin/curated/{curated_id}/document")
async def admin_download_curated_document(curated_id: str, current_user: Dict[str, Any] = Depends(get_admin_user)):
    """Stream the original uploaded curated source document from the FILES container."""
    def _get_meta():
        r = requests.get(f"{CONNECTORS_BASE}/curated/{curated_id}", timeout=15)
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Curated course not found")
        r.raise_for_status()
        return r.json()

    doc = await _run_sync(_get_meta)
    doc_path = str(doc.get("document_path") or "").strip()
    filename = doc.get("document_filename") or "document"
    if not doc_path:
        raise HTTPException(status_code=404, detail="No document file attached")

    # document_path stored as "<category>/<file>" or "uploads/<file>" inside FILES
    if "/" in doc_path:
        category, file_name = doc_path.split("/", 1)
    else:
        category, file_name = "uploads", doc_path

    files = _files_client()
    resp = await _run_sync(files.fetch_file, category, file_name)
    if resp.status_code == 404:
        # Fallback: serve extracted text directly if original binary was pruned
        text = doc.get("document_content") or ""
        return Response(
            content=text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'inline; filename="{filename}.txt"'},
        )
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail="Failed to fetch document from FILES")
    return Response(
        content=resp.content,
        media_type=resp.headers.get("content-type", "application/octet-stream"),
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.post("/admin/curated")
async def admin_upload_curated(
    file: UploadFile = File(...),
    title: str = Form(...),
    description: str = Form(""),
    category: str = Form("General"),
    start_date: str = Form(""),
    expiry_date: str = Form(""),
    theme_suggestion: str = Form("topic focused"),
    current_user: Dict[str, Any] = Depends(get_admin_user),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded document is empty")

    backend = _backend_client()
    filename = file.filename or "curated_doc.txt"
    content_type = file.content_type or "application/octet-stream"

    # 1. Store original document in FILES container
    upload_info = await _run_sync(backend.upload_source_bytes, filename, raw, content_type)
    file_id = upload_info["file_id"]
    source_uri = f"file://{file_id}"

    # 2. Extract document text via Connectors DataExtractor (with UTF-8 fallback)
    extracted_text = ""
    try:
        extracted = await _run_sync(backend.extract, source_uri)
        extracted_text = str((extracted.get("data") or {}).get("content") or "")
    except Exception:
        try:
            extracted_text = raw.decode("utf-8", errors="ignore")
        except Exception:
            extracted_text = ""

    # 3. Persist curated course record in PostgreSQL
    def _save():
        r = requests.post(
            f"{CONNECTORS_BASE}/curated",
            json={
                "title": title.strip(),
                "description": description.strip(),
                "category": (category or "General").strip(),
                "theme_suggestion": (theme_suggestion or "topic focused").strip(),
                "start_date": start_date.strip() or None,
                "expiry_date": expiry_date.strip() or None,
                "document_path": file_id,
                "document_filename": filename,
                "document_content": extracted_text,
                "created_by": current_user.get("username") or current_user.get("user_id"),
            },
            timeout=15,
        )
        r.raise_for_status()
        return r.json()

    created = await _run_sync(_save)

    # 3b. Index document chunks in Vectors service (non-blocking)
    def _ingest_vectors():
        if not extracted_text.strip():
            return {"indexed": False}
        try:
            vr = requests.post(
                f"{VECTORS_BASE}/ingest",
                json={
                    "doc_id": created["id"],
                    "title": created["title"],
                    "content": extracted_text,
                    "metadata": {
                        "category": created.get("category", "General"),
                        "filename": filename,
                    },
                },
                timeout=60,
            )
            return vr.json() if vr.status_code == 200 else {"indexed": False, "status_code": vr.status_code}
        except Exception as exc:
            return {"indexed": False, "error": str(exc)}

    await _run_sync(_ingest_vectors)

    # 4. Trigger Airflow DAG 1 (doc_quality_check) automatically
    dag_trigger = await _run_sync(
        graphs_client.trigger_dag,
        "doc_quality_check",
        {
            "curated_id": created["id"],
            "triggered_by": f"admin_upload:{current_user.get('username') or current_user['user_id']}",
        },
    )
    return {"curated_course": created, "doc_quality_dag": dag_trigger}


@router.delete("/admin/curated/{curated_id}")
async def admin_delete_curated(curated_id: str, current_user: Dict[str, Any] = Depends(get_admin_user)):
    def _del():
        r = requests.delete(f"{CONNECTORS_BASE}/curated/{curated_id}", timeout=15)
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Curated course not found or already archived")
        r.raise_for_status()
        return r.json()
    return await _run_sync(_del)


@router.post("/admin/curated/{curated_id}/archive")
async def admin_archive_curated(curated_id: str, current_user: Dict[str, Any] = Depends(get_admin_user)):
    def _archive():
        r = requests.post(f"{CONNECTORS_BASE}/curated/{curated_id}/archive", timeout=15)
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Curated course not found or already archived")
        r.raise_for_status()
        return r.json()
    return await _run_sync(_archive)


@router.post("/admin/curated/{curated_id}/restore")
async def admin_restore_curated(curated_id: str, current_user: Dict[str, Any] = Depends(get_admin_user)):
    def _restore():
        r = requests.post(f"{CONNECTORS_BASE}/curated/{curated_id}/restore", timeout=15)
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Archived curated course not found")
        r.raise_for_status()
        return r.json()
    return await _run_sync(_restore)


class CuratedChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    top_k: int = Field(default=4, ge=1, le=8)


@router.post("/admin/curated/{curated_id}/chat")
async def admin_chat_curated_document(
    curated_id: str,
    req: CuratedChatRequest,
    current_user: Dict[str, Any] = Depends(get_admin_user),
):
    """RAG-based Q&A over ANY curated document (approved, active, rejected, expired, or pending)."""
    def _get_doc():
        r = requests.get(f"{CONNECTORS_BASE}/curated/{curated_id}", timeout=15)
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Curated course not found")
        r.raise_for_status()
        return r.json()

    doc = await _run_sync(_get_doc)
    doc_content = str(doc.get("document_content") or "").strip()

    # Ensure document is indexed in Vectors service
    def _ensure_and_query():
        st = requests.get(f"{VECTORS_BASE}/documents/{curated_id}/status", timeout=10)
        chunks_count = st.json().get("chunks_count", 0) if st.status_code == 200 else 0
        if chunks_count == 0 and doc_content:
            ing = requests.post(
                f"{VECTORS_BASE}/ingest",
                json={
                    "doc_id": curated_id,
                    "title": doc.get("title", ""),
                    "content": doc_content,
                    "metadata": {
                        "category": doc.get("category", "General"),
                        "filename": doc.get("document_filename", ""),
                        "status": doc.get("status", ""),
                    },
                },
                timeout=60,
            )
            if ing.status_code == 200:
                chunks_count = ing.json().get("chunks_indexed", 0)
        qr = requests.post(
            f"{VECTORS_BASE}/query",
            json={"doc_id": curated_id, "question": req.question.strip(), "top_k": req.top_k},
            timeout=60,
        )
        qr.raise_for_status()
        return chunks_count, qr.json().get("results", [])

    chunks_count, retrieved = await _run_sync(_ensure_and_query)

    # Build grounded prompt with document metadata + retrieved passages
    passages_block = "\n\n".join(
        f"[Excerpt {i + 1} | relevance {r.get('score', 0):.2f}]\n{r.get('text', '')}"
        for i, r in enumerate(retrieved)
    ) or "(No text excerpts available.)"

    quality_report = doc.get("doc_quality_report") or {}
    quality_issues = quality_report.get("issues") or []
    grounded_prompt = (
        "You are an enterprise document review assistant. Answer the administrator's question "
        "STRICTLY using the document metadata and retrieved excerpts below. "
        "Be concise, clear, and cite excerpt numbers like [Excerpt 1] when relevant. "
        "If the answer is not in the provided excerpts, clearly say so.\n\n"
        f"DOCUMENT METADATA:\n"
        f"- Title: {doc.get('title', '')}\n"
        f"- Category: {doc.get('category', 'General')}\n"
        f"- Status: {'expired' if doc.get('is_expired') else doc.get('status', 'pending')}\n"
        f"- Quality Status: {doc.get('doc_quality_status', 'pending')} (score: {doc.get('doc_quality_score')})\n"
        f"- Quality Issues: {'; '.join(quality_issues) if quality_issues else 'None'}\n"
        f"- Expiry Date: {doc.get('expiry_date') or 'Never'}\n\n"
        f"RETRIEVED DOCUMENT EXCERPTS:\n{passages_block}\n\n"
        f"ADMIN QUESTION: {req.question.strip()}"
    )

    agents = _agents_client()
    chat_res = await _run_async(
        agents.mentoring_chat(
            user_id="platform-admin",
            message=grounded_prompt,
            mode="general",
            session_id=None,
            conversation_id=None,
        )
    )
    answer = chat_res.get("response") or chat_res.get("answer") or "No response generated."

    return {
        "curated_id": curated_id,
        "title": doc.get("title", ""),
        "doc_status": "expired" if doc.get("is_expired") else doc.get("status", "pending"),
        "chunks_count": chunks_count,
        "question": req.question.strip(),
        "answer": answer,
        "sources": [
            {
                "chunk_index": r.get("chunk_index", 0),
                "text": r.get("text", ""),
                "score": r.get("score", 0),
            }
            for r in retrieved
        ],
    }


@router.post("/admin/curated/{curated_id}/check-quality")
async def admin_recheck_curated_quality(curated_id: str, current_user: Dict[str, Any] = Depends(get_admin_user)):
    dag_trigger = await _run_sync(
        graphs_client.trigger_dag,
        "doc_quality_check",
        {
            "curated_id": curated_id,
            "triggered_by": f"admin_manual:{current_user.get('username') or current_user['user_id']}",
        },
    )
    return {"curated_id": curated_id, "dag_trigger": dag_trigger}


@router.post("/admin/curated/{curated_id}/generate")
async def admin_generate_curated_course(curated_id: str, current_user: Dict[str, Any] = Depends(get_admin_user)):
    """Create a shared catalog session linked to a curated doc and trigger course + quality DAG."""
    def _get_doc():
        r = requests.get(f"{CONNECTORS_BASE}/curated/{curated_id}", timeout=15)
        if r.status_code == 404:
            raise HTTPException(status_code=404, detail="Curated course not found")
        r.raise_for_status()
        return r.json()

    doc = await _run_sync(_get_doc)
    if doc.get("is_expired"):
        raise HTTPException(status_code=400, detail="Cannot generate a course from an expired document")
    if doc.get("doc_quality_status") == "rejected":
        raise HTTPException(status_code=400, detail="Cannot generate a course from a quality-rejected document")

    # Build a clean shared catalog session owned by system user_id="1"
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", doc["title"].lower()).strip("-")[:50] or curated_id
    session_id = f"catalog_{slug}_{curated_id[-6:]}"

    def _create_session():
        meta = {
            "is_free_catalog": True,
            "curated_id": curated_id,
            "course_slug": slug,
            "category": doc.get("category") or "Curated",
            "level": "beginner",
            "theme_suggestion": doc.get("theme_suggestion") or "topic focused",
            "start_date": doc.get("start_date"),
            "expiry_date": doc.get("expiry_date"),
            "is_expired": False,
            "course_status": "active",
        }
        plan = {
            "main_topic": doc["title"],
            "goal": doc.get("description") or f"Curated course with {meta['theme_suggestion']} style.",
            "estimated_time_hours": 3,
            "theme_suggestion": meta["theme_suggestion"],
            "roadmap": [
                {
                    "phase_number": 1,
                    "title": f"Module 1: Core Foundations ({doc['title']})",
                    "description": doc.get("description") or "",
                    "topics": [doc["title"]],
                    "estimated_hours": 3,
                }
            ],
        }
        r = requests.post(
            f"{CONNECTORS_BASE}/sessions",
            json={
                "user_id": "1",
                "mode": "reference",
                "session_id": session_id,
                "learning_plan": plan,
                "extracted_data": {"type": "document", "data": {"content": doc.get("document_content", "")[:12000]}},
                "metadata": meta,
            },
            timeout=20,
        )
        r.raise_for_status()
        return r.json()

    await _run_sync(_create_session)

    # Link session_id back onto curated_courses record
    def _link():
        r = requests.put(
            f"{CONNECTORS_BASE}/curated/{curated_id}",
            json={"session_id": session_id, "status": "generating"},
            timeout=15,
        )
        r.raise_for_status()
        return r.json()

    await _run_sync(_link)

    # Trigger course generation in Agents container
    agents = _agents_client()
    gen_result = await _run_async(agents.generate_course(session_id))

    # Update curated record to active
    def _mark_active():
        r = requests.put(
            f"{CONNECTORS_BASE}/curated/{curated_id}",
            json={"status": "active"},
            timeout=15,
        )
        r.raise_for_status()
        return r.json()

    await _run_sync(_mark_active)

    # Trigger Airflow DAG 3 (course_quality_check) + DAG 4 (course_image_pipeline) automatically
    dag_trigger = await _run_sync(
        graphs_client.trigger_dag,
        "course_quality_check",
        {
            "session_id": session_id,
            "curated_id": curated_id,
            "triggered_by": f"curated_generate:{current_user.get('username') or current_user['user_id']}",
        },
    )
    img_dag_trigger = await _run_sync(
        graphs_client.trigger_dag,
        "course_image_pipeline",
        {
            "session_id": session_id,
            "topic": doc["title"],
            "triggered_by": f"curated_generate:{current_user.get('username') or current_user['user_id']}",
        },
    )
    return {
        "curated_id": curated_id,
        "session_id": session_id,
        "generation": gen_result,
        "quality_check_dag": dag_trigger,
        "image_pipeline_dag": img_dag_trigger,
    }


@router.get("/admin/dags")
async def admin_list_dags(limit: int = Query(default=40, ge=1, le=200), current_user: Dict[str, Any] = Depends(get_admin_user)):
    airflow_health = await _run_sync(graphs_client.health)
    airflow_dags = await _run_sync(graphs_client.list_dags)

    def _runs():
        r = requests.get(f"{CONNECTORS_BASE}/dag-runs?limit={limit}", timeout=15)
        r.raise_for_status()
        return r.json()

    runs_data = await _run_sync(_runs)
    return {
        "airflow_health": airflow_health,
        "dags": airflow_dags.get("dags", []),
        "dag_runs": runs_data.get("dag_runs", []),
    }


@router.post("/admin/dags/{dag_id}/trigger")
async def admin_trigger_dag(
    dag_id: str,
    payload: Optional[Dict[str, Any]] = None,
    current_user: Dict[str, Any] = Depends(get_admin_user),
):
    allowed = {
        "doc_quality_check",
        "course_expiry_check",
        "course_quality_check",
        "course_image_pipeline",
    }
    if dag_id not in allowed:
        raise HTTPException(status_code=400, detail=f"Unknown DAG '{dag_id}'. Allowed: {sorted(allowed)}")
    conf = dict(payload or {})
    conf.setdefault("triggered_by", f"admin_manual:{current_user.get('username') or current_user['user_id']}")
    return await _run_sync(graphs_client.trigger_dag, dag_id, conf)
