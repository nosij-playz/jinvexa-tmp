"""FastAPI router for Scheduled YouTube Series inside Connectors container."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from Connectors.jinvexa.files_client import FilesContainerClient

files_client = FilesContainerClient()
from Connectors.jinvexa.youtube_store import youtube_store
from Connectors.jinvexa.youtube_uploader import youtube_credentials_status

router = APIRouter(prefix="/jinvexa/youtube", tags=["jinvexa-youtube-connectors"])


class SeriesCreateReq(BaseModel):
    title: str
    content: str
    filename: str = ""
    category: str = "General"
    playlist_id: str = ""
    daily_publish_time: str = "18:30"
    voice_pref: str = "auto"
    privacy_status: str = "private"
    requested_lessons: Optional[int] = None
    created_by: str = "platform-admin"
    generate_intro_video: bool = True


class RejectReq(BaseModel):
    reason: str = ""


class ApproveReq(BaseModel):
    approved_by: str = "platform-admin"


@router.get("/credentials-status")
def credentials_status():
    return youtube_credentials_status()


@router.get("/series")
def list_series():
    return {"series": youtube_store.list_series(), "youtube_credentials": youtube_credentials_status()}


@router.post("/series")
def create_series(req: SeriesCreateReq):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Series title is required")
    return youtube_store.create_series(
        title=req.title,
        content=req.content,
        filename=req.filename,
        category=req.category,
        playlist_id=req.playlist_id,
        daily_publish_time=req.daily_publish_time,
        voice_pref=req.voice_pref,
        privacy_status=req.privacy_status,
        requested_lessons=req.requested_lessons,
        created_by=req.created_by,
        generate_intro_video=req.generate_intro_video,
    )


@router.get("/series/{series_id}")
def get_series(series_id: str):
    s = youtube_store.get_series(series_id)
    if not s:
        raise HTTPException(status_code=404, detail="YouTube series not found")
    return s


@router.post("/series/{series_id}/audit")
def audit_series(series_id: str):
    s = youtube_store.audit_series(series_id)
    if not s:
        raise HTTPException(status_code=404, detail="YouTube series not found")
    return s


@router.post("/series/{series_id}/approve")
def approve_series(series_id: str, req: ApproveReq):
    try:
        s = youtube_store.approve_series(series_id, approved_by=req.approved_by)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not s:
        raise HTTPException(status_code=404, detail="YouTube series not found")
    return s


@router.post("/series/{series_id}/reject")
def reject_series(series_id: str, req: RejectReq):
    s = youtube_store.reject_series(series_id, reason=req.reason)
    if not s:
        raise HTTPException(status_code=404, detail="YouTube series not found")
    return s


@router.delete("/series/{series_id}")
def delete_series(series_id: str, delete_youtube: bool = False):
    res = youtube_store.delete_series(series_id, delete_youtube=delete_youtube)
    if not res:
        raise HTTPException(status_code=404, detail="YouTube series not found")
    return res


@router.post("/series/{series_id}/episodes/{ep_id}/publish")
def publish_episode(series_id: str, ep_id: str):
    try:
        return youtube_store.publish_episode(series_id, ep_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/series/{series_id}/episodes/{ep_id}/video")
def get_episode_video(series_id: str, ep_id: str):
    s = youtube_store.get_series(series_id)
    if not s:
        raise HTTPException(status_code=404, detail="YouTube series not found")
    ep = next((e for e in s["episodes"] if e["id"] == ep_id), None)
    if not ep or not ep.get("video_file_path"):
        raise HTTPException(status_code=404, detail="Episode video not generated yet")
    data = files_client.read_bytes("youtube", ep["video_file_path"])
    if not data:
        raise HTTPException(status_code=404, detail="Episode video file missing")
    return Response(content=data, media_type="video/mp4")


@router.get("/series/{series_id}/episodes/{ep_id}/captions")
def get_episode_captions(series_id: str, ep_id: str):
    s = youtube_store.get_series(series_id)
    if not s:
        raise HTTPException(status_code=404, detail="YouTube series not found")
    ep = next((e for e in s["episodes"] if e["id"] == ep_id), None)
    if not ep or not ep.get("vtt_file_path"):
        raise HTTPException(status_code=404, detail="Episode captions not available")
    data = files_client.read_bytes("youtube", ep["vtt_file_path"])
    if not data:
        raise HTTPException(status_code=404, detail="Episode captions file missing")
    return Response(content=data, media_type="text/vtt")


@router.post("/dispatch-due")
def dispatch_due():
    return youtube_store.dispatch_due()
