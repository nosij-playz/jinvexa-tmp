"""Jinvexa backend & connectors router mounted at /jinvexa inside the Connectors container."""

import os
import asyncio
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from Connectors.vault_client import vault_client
from Connectors.jinvexa.AuthManager import AuthManager
from Connectors.jinvexa.DataExtractor import DataExtract
from Connectors.jinvexa.MemoryHandler import MemoryHandler
from Connectors.jinvexa.curated_store import curated_store
from Connectors.jinvexa.image_fetcher import fetch_topic_image
from Connectors.jinvexa.db_config import postgres_db
from Connectors.jinvexa.files_client import FilesContainerClient
from Connectors.jinvexa.models.SessionMemory import SessionMemory
from Connectors.jinvexa.models.UserProfile import UserProfile
from Connectors.jinvexa.llm_client import get_llm_settings
from Connectors.jinvexa.tts import TextToSpeech
from Connectors.jinvexa.video_generator import ensure_minimum_audio_duration, render_chapter_video

storage_cfg = vault_client.get_secret("jinvexa/storage")
STORAGE_TYPE = storage_cfg.get("STORAGE_TYPE", "postgres")

files_client = FilesContainerClient(product="jinvexa")
auth_manager = AuthManager()
memory_handler = MemoryHandler(storage_type=STORAGE_TYPE, files_client=files_client)
data_extractor = DataExtract()
tts_engine = TextToSpeech()

router = APIRouter(prefix="/jinvexa", tags=["jinvexa-connectors"])


# ==================== SCHEMAS ====================

class ExtractRequest(BaseModel):
    source: str
    original_source: Optional[str] = None


class TTSRequest(BaseModel):
    text: str
    gender: str = "female"
    filename: str = "speech.mp3"


class VideoRenderRequest(BaseModel):
    session_id: str
    topic: str
    course_title: str
    lesson_text: str
    gender: str = "female"
    audio_file: Optional[str] = None


class ImageFetchRequest(BaseModel):
    topic: str
    filename: Optional[str] = None
    attempt: int = 0
    exclude_sources: List[str] = []


class AuthRequest(BaseModel):
    username: str
    password: str


class CreateSessionRequest(BaseModel):
    user_id: str
    mode: str
    extracted_data: Optional[Dict[str, Any]] = None
    concepts: Optional[Dict[str, Any]] = None
    knowledge_graph: Optional[Dict[str, Any]] = None
    gap_analysis: Optional[Dict[str, Any]] = None
    learning_plan: Optional[Dict[str, Any]] = None
    user_profile: Optional[Dict[str, Any]] = None
    initial_message: Optional[str] = None
    session_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class UpdateSessionRequest(BaseModel):
    session: Dict[str, Any]


class AddMessageRequest(BaseModel):
    role: str
    message: str


class SaveProfileRequest(BaseModel):
    profile: Dict[str, Any]


class SaveLessonRequest(BaseModel):
    session_id: str
    topic: str
    phase_title: str
    lesson_text: str


class ReadLessonRequest(BaseModel):
    lesson_file: str


class SaveManifestRequest(BaseModel):
    manifest: List[Dict[str, Any]]
    main_topic: str


class SaveAudioMetadataRequest(BaseModel):
    session_id: str
    topic: str
    audio_file: str
    gender: str


class SaveCourseMetadataRequest(BaseModel):
    course_content: Dict[str, Any]


class SaveAssignmentRequest(BaseModel):
    assignment: Dict[str, Any]


class SaveResultRequest(BaseModel):
    user_id: str
    assignment_id: str
    result: Dict[str, Any]


class SaveProgressRequest(BaseModel):
    progress: Dict[str, Any]


class CreateMentoringConvRequest(BaseModel):
    user_id: str
    session_id: Optional[str] = None
    mode: str = "session"


class AddMentoringMessageRequest(BaseModel):
    role: str
    content: str


# ==================== HEALTH ====================

@router.get("/health")
def health():
    llm = get_llm_settings()
    return {
        "status": "ok",
        "product": "jinvexa",
        "database": "postgres",
        "storage_type": memory_handler.storage_type,
        "postgres_connected": postgres_db.is_connected(),
        "primary_provider": llm["primary_provider"],
        "vision_model": llm["vision_model"],
    }


# ==================== EXTRACTION & TTS CONNECTORS ====================

@router.post("/extract")
def extract(req: ExtractRequest) -> Dict[str, Any]:
    source = req.source.strip()
    if not source:
        raise HTTPException(status_code=400, detail="source is required")

    if source.startswith("file://"):
        file_id = source[len("file://"):]
        raw = files_client.read_bytes("uploads", file_id)
        if raw is None:
            raise HTTPException(status_code=404, detail=f"Uploaded file not found in FILES container: {file_id}")

        suffix = Path(file_id).suffix or ".bin"
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(raw)
                tmp_path = tmp.name
            result = data_extractor.extract(tmp_path)
            if req.original_source and isinstance(result.get("metadata"), dict):
                result["metadata"]["source"] = req.original_source
            return result
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.remove(tmp_path)

    try:
        return data_extractor.extract(source)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/tts")
async def synthesize_tts(req: TTSRequest) -> Dict[str, Any]:
    if not req.text or len(req.text.strip()) < 2:
        raise HTTPException(status_code=400, detail="text is too short for TTS")

    safe_name = Path(req.filename or "speech.mp3").name
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
            tmp_path = tmp.name

        await tts_engine.speak_async(txt=req.text, gender=req.gender, output=tmp_path)
        audio_bytes = Path(tmp_path).read_bytes()
        if not audio_bytes:
            raise RuntimeError("Generated audio file was empty")

        stored_path = files_client.upload_bytes("audio", safe_name, audio_bytes, content_type="audio/mpeg")
        return {"file_path": stored_path, "size": len(audio_bytes)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"TTS failed: {exc}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


@router.post("/video/render")
async def render_video_chapter(req: VideoRenderRequest) -> Dict[str, Any]:
    """Create one narrated, captioned educational video and store it in FILES."""
    script = req.lesson_text.strip()
    if len(script) < 20:
        raise HTTPException(status_code=400, detail="Lesson text is too short to create a video chapter")
    if len(script) > 30000:
        raise HTTPException(status_code=413, detail="Lesson text exceeds the video chapter limit")

    safe_session = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in req.session_id)[:90] or "course"
    safe_topic = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in req.topic)[:70] or "chapter"
    digest = __import__("hashlib").sha256(f"{req.session_id}:{req.topic}:{script}".encode("utf-8")).hexdigest()[:12]
    audio_path = (req.audio_file or "").removeprefix("jinvexa/audio/").lstrip("/")
    audio_bytes = files_client.read_bytes("audio", audio_path) if audio_path else None
    stored_audio = req.audio_file if audio_bytes else None
    if not audio_bytes:
        clean_script = re.sub(r"\s+", " ", re.sub(r"[*_`#]", "", script)).strip()[:5000]
        if len(clean_script) < 10:
            raise HTTPException(status_code=400, detail="Lesson has no usable narration text")
        temp_audio = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                temp_audio = tmp.name
            await tts_engine.speak_async(clean_script, req.gender, temp_audio)
            audio_bytes = Path(temp_audio).read_bytes()
            if not audio_bytes:
                raise RuntimeError("Text-to-speech returned an empty audio file")
            stored_audio = files_client.upload_bytes("audio", f"{safe_session}_{digest}.mp3", audio_bytes, "audio/mpeg")
            memory_handler.save_audio_metadata(req.session_id, req.topic, stored_audio, req.gender)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Narration generation failed: {exc}") from exc
        finally:
            if temp_audio and os.path.exists(temp_audio):
                os.remove(temp_audio)

    try:
        audio_bytes, narration_duration, audio_duration = ensure_minimum_audio_duration(audio_bytes)
        # Keep audio chapter playback itself above the floor, not just the MP4 muxed copy.
        audio_source_name = (stored_audio or f"jinvexa/audio/{safe_session}_{digest}.mp3").removeprefix("jinvexa/audio/")
        audio_name = str(Path(audio_source_name).with_suffix(".mp3"))
        stored_audio = files_client.upload_bytes("audio", audio_name, audio_bytes, "audio/mpeg")
        video_bytes, caption_bytes, duration = await asyncio.to_thread(
            render_chapter_video, script, req.course_title, req.topic, audio_bytes, narration_duration
        )
        video_file = files_client.upload_bytes("videos", f"{safe_session}_{digest}.mp4", video_bytes, "video/mp4")
        captions_file = files_client.upload_bytes("captions", f"{safe_session}_{digest}.vtt", caption_bytes, "text/vtt")
        return {
            "video_file": video_file,
            "audio_file": stored_audio,
            "captions_file": captions_file,
            "duration_seconds": round(duration, 2),
            "audio_duration_seconds": round(audio_duration, 2),
            "width": 1280,
            "height": 720,
            "fps": 24,
            "codec": "h264",
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Video chapter render failed: {exc}") from exc


@router.post("/images/fetch")
def fetch_and_store_image(req: ImageFetchRequest) -> Dict[str, Any]:
    """Fetch a real topic cover photograph and persist it in FILES (supports retry/exclude)."""
    import hashlib
    if not req.topic or len(req.topic.strip()) < 2:
        raise HTTPException(status_code=400, detail="topic is required")
    data, mime, source = fetch_topic_image(
        req.topic.strip(),
        attempt=req.attempt,
        exclude_sources=req.exclude_sources,
    )
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/svg+xml": ".svg"}.get(mime, ".jpg")
    base = Path(req.filename or "cover").stem
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in base).strip("_")[:80] or "cover"
    final_name = f"{safe_name}{ext}"
    stored_path = files_client.upload_bytes("images", final_name, data, content_type=mime)
    return {
        "file_path": stored_path,
        "filename": final_name,
        "mime_type": mime,
        "content_type": mime,
        "source": source,
        "size": len(data),
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "attempt": req.attempt,
    }


# ==================== AUTH ====================

@router.post("/auth/authenticate")
def authenticate(req: AuthRequest):
    return {"user_id": auth_manager.authenticate(req.username, req.password)}


@router.get("/auth/users")
def list_users():
    return {"users": auth_manager.list_users()}


@router.post("/auth/users")
def add_user(req: AuthRequest):
    return {"user_id": auth_manager.add_user(req.username, req.password)}


@router.get("/auth/stats")
def auth_stats():
    return auth_manager.get_stats()


# ==================== SESSIONS & PROFILES ====================

@router.post("/sessions")
def create_session(req: CreateSessionRequest):
    profile_obj = UserProfile.from_dict(req.user_profile) if req.user_profile else None
    session = memory_handler.create_session(
        user_id=req.user_id,
        mode=req.mode,
        extracted_data=req.extracted_data,
        concepts=req.concepts,
        knowledge_graph=req.knowledge_graph,
        gap_analysis=req.gap_analysis,
        learning_plan=req.learning_plan,
        user_profile=profile_obj,
        initial_message=req.initial_message,
        session_id=req.session_id,
        metadata=req.metadata,
    )
    return {"session": session.to_dict()}


@router.get("/sessions/with-plans")
def list_sessions_with_plans():
    return {"sessions": memory_handler.list_sessions_with_plans()}


@router.get("/sessions/user/{user_id}")
def get_user_sessions(user_id: str, limit: int = 10):
    return {"sessions": [s.to_dict() for s in memory_handler.get_user_sessions(user_id, limit=limit)]}


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    session = memory_handler.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session": session.to_dict()}


@router.put("/sessions/{session_id}")
def update_session(session_id: str, req: UpdateSessionRequest):
    data = dict(req.session)
    data["session_id"] = session_id
    memory_handler.update_session(SessionMemory.from_dict(data))
    return {"status": "updated"}


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    memory_handler.delete_session(session_id)
    return {"status": "deleted"}


@router.post("/sessions/{session_id}/messages")
def add_session_message(session_id: str, req: AddMessageRequest):
    memory_handler.add_conversation_message(session_id, req.role, req.message)
    return {"status": "ok"}


@router.get("/sessions/{session_id}/messages")
def get_session_messages(session_id: str):
    return {"messages": memory_handler.get_conversation_history(session_id)}


@router.delete("/sessions/{session_id}/messages")
def clear_session_messages(session_id: str):
    memory_handler.clear_conversation_history(session_id)
    return {"status": "cleared"}


@router.get("/profiles")
def list_profiles():
    return {"profiles": memory_handler.list_profiles()}


@router.get("/profiles/{user_id}")
def load_profile(user_id: str):
    profile = memory_handler.load_profile(user_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")
    return {"profile": profile.to_dict()}


@router.put("/profiles/{user_id}")
def save_profile(user_id: str, req: SaveProfileRequest):
    data = dict(req.profile)
    data["user_id"] = str(user_id)
    memory_handler.save_profile(UserProfile.from_dict(data))
    return {"status": "saved"}


@router.delete("/profiles/{user_id}")
def delete_profile(user_id: str):
    memory_handler.delete_profile(user_id)
    return {"status": "deleted"}


@router.get("/stats/user/{user_id}")
def get_user_stats(user_id: str):
    return memory_handler.get_user_stats(user_id)


@router.get("/stats/global")
def get_global_stats():
    return memory_handler.get_global_stats()


# ==================== FILES DELEGATED TO FILES CONTAINER ====================

@router.post("/files/lessons")
def save_lesson(req: SaveLessonRequest):
    return {"file_path": memory_handler.save_lesson(req.session_id, req.topic, req.phase_title, req.lesson_text)}


@router.post("/files/lessons/read")
def read_lesson(req: ReadLessonRequest):
    return {"content": memory_handler.get_lesson_content(req.lesson_file)}


@router.post("/files/manifests/{session_id}")
def save_manifest(session_id: str, req: SaveManifestRequest):
    memory_handler.save_manifest(session_id, req.manifest, req.main_topic)
    return {"status": "saved"}


@router.get("/files/manifests/{session_id}")
def get_manifest(session_id: str):
    return memory_handler.get_manifest(session_id)


@router.post("/files/audio/metadata")
def save_audio_metadata(req: SaveAudioMetadataRequest):
    memory_handler.save_audio_metadata(req.session_id, req.topic, req.audio_file, req.gender)
    return {"status": "saved"}


@router.post("/files/courses/{session_id}/metadata")
def save_course_metadata(session_id: str, req: SaveCourseMetadataRequest):
    memory_handler.save_course_metadata(session_id, req.course_content)
    return {"status": "saved"}


@router.post("/files/uploads")
async def upload_source_file(file: UploadFile = File(...)):
    orig_name = Path(file.filename or "upload.bin").name
    file_id = f"{uuid.uuid4().hex}_{orig_name}"
    content = await file.read()
    stored = files_client.upload_bytes("uploads", file_id, content)
    return {"file_id": file_id, "path": stored, "filename": orig_name, "size": len(content)}


# ==================== ASSIGNMENTS & PROGRESS ====================

@router.post("/assignments")
def save_assignment(req: SaveAssignmentRequest):
    return {"assignment_id": memory_handler.save_assignment(req.assignment)}


@router.get("/assignments/session/{session_id}")
def list_assignments(session_id: str):
    return {"assignments": memory_handler.list_assignments(session_id)}


@router.get("/assignments/{assignment_id}")
def get_assignment(assignment_id: str):
    a = memory_handler.get_assignment(assignment_id)
    if not a:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return {"assignment": a}


@router.post("/results")
def save_result(req: SaveResultRequest):
    return {"path": memory_handler.save_assignment_result(req.user_id, req.assignment_id, req.result)}


@router.get("/results/user/{user_id}")
def get_user_results(user_id: str):
    return {"results": memory_handler.get_user_results(user_id)}


@router.post("/progress/{user_id}")
def save_progress(user_id: str, req: SaveProgressRequest):
    return {"path": memory_handler.save_progress_summary(user_id, req.progress)}


# ==================== MENTORING ====================

@router.post("/mentoring/conversations")
def create_mentoring_conv(req: CreateMentoringConvRequest):
    return {"conversation_id": memory_handler.create_mentoring_conversation(req.user_id, req.session_id, req.mode)}


@router.get("/mentoring/conversations/user/{user_id}")
def list_mentoring_convs(user_id: str):
    return {"conversations": memory_handler.list_mentoring_conversations(user_id)}


@router.get("/mentoring/conversations/{conversation_id}")
def get_mentoring_conv_info(conversation_id: str):
    info = memory_handler.get_mentoring_conversation_info(conversation_id)
    if not info:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"info": info}


@router.post("/mentoring/conversations/{conversation_id}/messages")
def add_mentoring_msg(conversation_id: str, req: AddMentoringMessageRequest):
    memory_handler.add_mentoring_message(conversation_id, req.role, req.content)
    return {"status": "ok"}


@router.get("/mentoring/conversations/{conversation_id}/messages")
def get_mentoring_msgs(conversation_id: str, limit: int = 20):
    return {"messages": memory_handler.get_mentoring_conversation_history(conversation_id, limit=limit)}


@router.post("/mentoring/conversations/{conversation_id}/manage")
def manage_mentoring(conversation_id: str):
    memory_handler.manage_mentoring_history(conversation_id)
    return {"status": "ok"}


@router.get("/mentoring/session-content/{session_id}")
def get_mentoring_session_content(session_id: str):
    return memory_handler.get_mentoring_session_content(session_id)


@router.get("/mentoring/user-content/{user_id}")
def get_mentoring_user_content(user_id: str):
    return memory_handler.get_mentoring_all_user_content(user_id)


@router.get("/mentoring/session-topic/{session_id}")
def get_mentoring_session_topic(session_id: str):
    return {"topic": memory_handler.get_mentoring_session_topic(session_id)}


# ==================== CURATED COURSES & AIRFLOW DAG RUNS ====================

class CuratedCreateRequest(BaseModel):
    title: str
    description: str = ""
    category: str = "General"
    theme_suggestion: str = "topic focused"
    start_date: Optional[str] = None
    expiry_date: Optional[str] = None
    document_path: Optional[str] = None
    document_filename: Optional[str] = None
    document_content: str = ""
    created_by: Optional[str] = "admin"


class CuratedUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    theme_suggestion: Optional[str] = None
    start_date: Optional[str] = None
    expiry_date: Optional[str] = None
    document_path: Optional[str] = None
    document_filename: Optional[str] = None
    document_content: Optional[str] = None
    status: Optional[str] = None
    is_expired: Optional[bool] = None
    doc_quality_status: Optional[str] = None
    doc_quality_score: Optional[int] = None
    doc_quality_report: Optional[Dict[str, Any]] = None
    course_quality_status: Optional[str] = None
    course_quality_score: Optional[int] = None
    course_quality_report: Optional[Dict[str, Any]] = None
    session_id: Optional[str] = None


class ExpireCheckRequest(BaseModel):
    as_of_date: Optional[str] = None


class DagRunCreateRequest(BaseModel):
    dag_id: str
    dag_run_id: str
    target_type: str = "batch"
    target_id: str = ""
    state: str = "success"
    result_summary: Dict[str, Any] = {}
    triggered_by: str = "airflow"
    started_at: Optional[str] = None
    finished_at: Optional[str] = None


@router.get("/curated")
def list_curated_courses(include_content: bool = False, include_archived: bool = False):
    return {"curated_courses": curated_store.list_curated(include_content=include_content, include_archived=include_archived)}


@router.get("/curated/{curated_id}")
def get_curated_course(curated_id: str):
    item = curated_store.get_curated(curated_id)
    if not item:
        raise HTTPException(status_code=404, detail="Curated course not found")
    return item


@router.post("/curated")
def create_curated_course(req: CuratedCreateRequest):
    return curated_store.create_curated(req.model_dump())


@router.put("/curated/{curated_id}")
def update_curated_course(curated_id: str, req: CuratedUpdateRequest):
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    updated = curated_store.update_curated(curated_id, patch)
    if not updated:
        raise HTTPException(status_code=404, detail="Curated course not found")
    return updated


@router.delete("/curated/{curated_id}")
def delete_curated_course(curated_id: str):
    if not curated_store.archive_curated(curated_id):
        raise HTTPException(status_code=404, detail="Curated course not found or already archived")
    return {"status": "archived", "id": curated_id}


@router.post("/curated/{curated_id}/archive")
def archive_curated_course(curated_id: str):
    if not curated_store.archive_curated(curated_id):
        raise HTTPException(status_code=404, detail="Curated course not found or already archived")
    return {"status": "archived", "id": curated_id}


@router.post("/curated/{curated_id}/restore")
def restore_curated_course(curated_id: str):
    if not curated_store.restore_curated(curated_id):
        raise HTTPException(status_code=404, detail="Archived curated course not found")
    return {"status": "restored", "id": curated_id}


@router.post("/curated/expire-check")
def run_curated_expire_check(req: ExpireCheckRequest):
    result = curated_store.expire_overdue_curated(as_of_date=req.as_of_date)
    # Evict expired sessions from MemoryHandler in-memory cache so UI sees Course Expired immediately
    for sid in result.get("affected_sessions", []):
        memory_handler._cache.pop(sid, None)
    return result


@router.post("/dag-runs")
def log_dag_run(req: DagRunCreateRequest):
    return curated_store.log_dag_run(req.model_dump())


@router.get("/dag-runs")
def list_dag_runs(dag_id: Optional[str] = None, limit: int = 50):
    return {"dag_runs": curated_store.list_dag_runs(dag_id=dag_id, limit=limit)}
