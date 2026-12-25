"""Dedicated CPU-limited media rendering API, separate from the main connectors API."""

import asyncio
import hashlib
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel

from Connectors.jinvexa.files_client import FilesContainerClient
from Connectors.jinvexa.tts import TextToSpeech, markdown_to_speech
from Connectors.jinvexa.video_generator import (
    ensure_minimum_audio_duration,
    extract_poster_frame,
    render_chapter_video,
)

logger = logging.getLogger("Connectors.media_worker")
router = APIRouter()
files_client = FilesContainerClient(product="jinvexa")
tts_engine = TextToSpeech()
render_slots = asyncio.Semaphore(max(1, int(os.getenv("MEDIA_CONCURRENCY", "1"))))


class VideoRenderRequest(BaseModel):
    session_id: str
    topic: str
    course_title: str
    lesson_text: str
    gender: str = "female"
    audio_file: Optional[str] = None


@router.post("/jinvexa/video/render")
async def render_video_chapter(req: VideoRenderRequest):
    script = req.lesson_text.strip()
    if len(script) < 20:
        raise HTTPException(status_code=400, detail="Lesson text is too short to create a video chapter")
    if len(script) > 30000:
        raise HTTPException(status_code=413, detail="Lesson text exceeds the video chapter limit")

    safe_session = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in req.session_id)[:90] or "course"
    digest = hashlib.sha256(f"{req.session_id}:{req.topic}:{script}".encode("utf-8")).hexdigest()[:12]
    audio_path = (req.audio_file or "").removeprefix("jinvexa/audio/").lstrip("/")
    audio_bytes = files_client.read_bytes("audio", audio_path) if audio_path else None
    stored_audio = req.audio_file if audio_bytes else None
    word_cues = None

    async with render_slots:
        if not audio_bytes:
            clean_script = markdown_to_speech(script)[:5000].strip()
            if len(clean_script) < 10:
                raise HTTPException(status_code=400, detail="Lesson has no usable narration text")
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                temp_audio = tmp.name
            try:
                _, word_cues = await tts_engine.synthesize_with_timings(clean_script, req.gender, temp_audio)
                audio_bytes = Path(temp_audio).read_bytes()
                if not audio_bytes:
                    raise RuntimeError("Text-to-speech returned an empty audio file")
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Narration generation failed: {exc}") from exc
            finally:
                if os.path.exists(temp_audio):
                    os.remove(temp_audio)

        try:
            audio_bytes, narration_duration, audio_duration = ensure_minimum_audio_duration(audio_bytes)
            stored_audio = files_client.upload_bytes("audio", f"{safe_session}_{digest}.mp3", audio_bytes, "audio/mpeg")
            video_bytes, caption_bytes, duration = await asyncio.to_thread(
                render_chapter_video, script, req.course_title, req.topic, audio_bytes, narration_duration, word_cues
            )
            video_file = files_client.upload_bytes("videos", f"{safe_session}_{digest}.mp4", video_bytes, "video/mp4")
            captions_file = files_client.upload_bytes("captions", f"{safe_session}_{digest}.vtt", caption_bytes, "text/vtt")
            poster_file = None
            try:
                poster_bytes = await asyncio.to_thread(extract_poster_frame, video_bytes, 1.2)
                if poster_bytes:
                    poster_file = files_client.upload_bytes("images", f"poster_{safe_session}_{digest}.png", poster_bytes, "image/png")
            except Exception:
                logger.warning("Poster extraction failed for session=%s topic=%s", req.session_id, req.topic, exc_info=True)
                poster_file = None
            return {
                "video_file": video_file, "audio_file": stored_audio, "captions_file": captions_file,
                "poster_file": poster_file,
                "duration_seconds": round(duration, 2), "audio_duration_seconds": round(audio_duration, 2),
                "width": 1280, "height": 720, "fps": 24, "codec": "h264",
            }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Video chapter render failed: {exc}") from exc


# Standalone FastAPI app kept for compatibility; Connectors/connectors.py mounts `router` directly.
app = FastAPI(title="Jinvexa Media Worker")
app.include_router(router)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "media-worker", "concurrency": int(os.getenv("MEDIA_CONCURRENCY", "1"))}
