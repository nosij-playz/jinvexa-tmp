"""FastAPI BFF router for the Jinvexa web GUI and API clients mounted at /api/v1/jinvexa."""

from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import requests
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from App.jinvexa.clients import (
    AgentsClient,
    AuthClient,
    BackendClient,
    FilesProxyClient,
    UserProfile,
)
from App.jinvexa.security import create_access_token, get_current_user

router = APIRouter(prefix="/api/v1/jinvexa", tags=["jinvexa"])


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


def _require_owned_session(backend: BackendClient, session_id: str, user_id: str):
    session = backend.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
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
async def login(req: AuthCredentialsRequest):
    auth = _auth_client()
    user_id = await _run_sync(auth.authenticate, req.username, req.password)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    token = create_access_token(user_id=user_id, username=req.username)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"user_id": str(user_id), "username": req.username},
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
    return {
        "user": current_user,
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

@router.get("/courses")
async def list_courses(current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    uid = current_user["user_id"]
    sessions = await _run_sync(backend.get_user_sessions, uid, 50)
    courses: List[Dict[str, Any]] = []
    for s in sessions:
        manifest = await _run_sync(backend.get_manifest, s.session_id)
        watch_order = manifest.get("watch_order", []) if isinstance(manifest, dict) else []
        plan = s.learning_plan or {}
        concepts = s.concepts or {}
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
            "estimated_time_hours": plan.get("estimated_time_hours", 0),
            "phase_count": len(plan.get("roadmap", [])),
            "has_plan": bool(s.learning_plan),
            "has_course": len(watch_order) > 0,
            "total_lessons": len(watch_order),
            "created_at": s.created_at,
            "last_accessed": s.last_accessed,
        })
    return {"courses": courses}


@router.post("/courses/{session_id}/generate")
async def generate_course(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    return await _run_async(agents.generate_course(session_id))


@router.get("/courses/{session_id}/status")
async def get_course_status(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    agents = _agents_client()
    await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    return await _run_async(agents.get_teaching_status(session_id))


@router.get("/courses/{session_id}/curriculum")
async def get_course_curriculum(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    session = await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    manifest = await _run_sync(backend.get_manifest, session_id)
    lessons = []
    for idx, item in enumerate(manifest.get("watch_order", []) if isinstance(manifest, dict) else []):
        enriched = dict(item)
        enriched["index"] = idx
        audio_file = item.get("audio_file") or ""
        enriched["audio_url"] = f"/api/v1/jinvexa/media/audio/{Path(audio_file).name}" if audio_file else None
        lessons.append(enriched)
    return {
        "session_id": session_id,
        "main_topic": (
            (manifest or {}).get("main_topic")
            or (session.learning_plan or {}).get("main_topic")
            or (session.concepts or {}).get("main_topic")
            or "Course"
        ),
        "learning_plan": session.learning_plan,
        "knowledge_graph": session.knowledge_graph,
        "gap_analysis": session.gap_analysis,
        "concepts": session.concepts,
        "lessons": lessons,
    }


@router.get("/courses/{session_id}/lessons/content")
async def get_lesson_content(
    session_id: str,
    lesson_file: str = Query(..., min_length=1),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    backend = _backend_client()
    await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    content = await _run_sync(backend.get_lesson_content, lesson_file)
    if not content:
        raise HTTPException(status_code=404, detail="Lesson content not found")
    return {"lesson_file": lesson_file, "content": content, "format": "markdown"}


@router.get("/media/audio/{filename:path}")
async def stream_audio(filename: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    files = _files_client()
    resp = await _run_sync(files.fetch_file, "audio", filename)
    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="Audio file not found")
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail="Failed to stream audio from FILES")
    return Response(
        content=resp.content,
        media_type=resp.headers.get("content-type", "audio/mpeg"),
        headers={"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"},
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
    await _run_sync(_require_owned_session, backend, session_id, current_user["user_id"])
    return {"assignments": await _run_sync(backend.list_assignments, session_id)}


@router.get("/assignments/{assignment_id}")
async def get_assignment(assignment_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    backend = _backend_client()
    assignment = await _run_sync(backend.get_assignment, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")
    sid = assignment.get("session_id")
    if sid:
        await _run_sync(_require_owned_session, backend, sid, current_user["user_id"])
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
        await _run_sync(_require_owned_session, backend, sid, uid)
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
        await _run_sync(_require_owned_session, backend, req.session_id, uid)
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
