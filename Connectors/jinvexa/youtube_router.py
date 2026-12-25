"""FastAPI router for Scheduled YouTube Series inside Connectors container."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from Connectors.jinvexa.files_client import FilesContainerClient

files_client = FilesContainerClient()
from Connectors.jinvexa.youtube_store import youtube_store
from Connectors.jinvexa.youtube_uploader import (
    create_youtube_playlist,
    delete_youtube_playlist,
    fetch_channel_analytics,
    youtube_credentials_status,
)

router = APIRouter(prefix="/jinvexa/youtube", tags=["jinvexa-youtube-connectors"])


class SeriesCreateReq(BaseModel):
    title: str
    content: str
    filename: str = ""
    category: str = "General"
    playlist_id: str = ""
    daily_publish_time: str = "18:30"
    start_date: str = ""
    voice_pref: str = "auto"
    privacy_status: str = "public"
    requested_lessons: Optional[int] = None
    created_by: str = "platform-admin"
    generate_intro_video: bool = True


class RejectReq(BaseModel):
    reason: str = ""


class ApproveReq(BaseModel):
    approved_by: str = "platform-admin"


class PlaylistCreateReq(BaseModel):
    title: str
    description: str = ""
    privacy_status: str = "public"


@router.post("/playlists")
def create_playlist(req: PlaylistCreateReq):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Playlist title is required")
    res = create_youtube_playlist(req.title, req.description, req.privacy_status)
    if not res.get("created"):
        raise HTTPException(status_code=400, detail=res.get("error", "Could not create playlist"))
    return res


@router.delete("/playlists/{playlist_id}")
def remove_playlist(playlist_id: str):
    res = delete_youtube_playlist(playlist_id)
    if not res.get("deleted"):
        raise HTTPException(status_code=400, detail=res.get("error", "Could not delete playlist"))
    return res


@router.get("/credentials-status")
def credentials_status():
    return youtube_credentials_status()


@router.get("/analytics")
def youtube_analytics():
    youtube_store.ensure_tables()
    from datetime import datetime, timezone
    from Connectors.jinvexa.db_config import postgres_db

    video_ids = []
    next_ep = None
    now_utc = datetime.now(timezone.utc)
    with postgres_db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT youtube_video_id FROM youtube_episodes WHERE youtube_video_id <> ''")
            video_ids = [r["youtube_video_id"] for r in cur.fetchall()]
            cur.execute(
                """
                SELECT e.id, e.series_id, s.title AS series_title, e.episode_number, e.is_intro,
                       e.title, e.scheduled_at, e.status, s.daily_publish_time, s.theme_name
                FROM youtube_episodes e
                JOIN youtube_series s ON s.id = e.series_id
                WHERE s.status = 'active' AND e.status IN ('scheduled', 'ready', 'failed') AND e.scheduled_at IS NOT NULL
                ORDER BY e.scheduled_at ASC
                LIMIT 10
                """
            )
            candidates = cur.fetchall()

    for row in candidates:
        try:
            dt = datetime.fromisoformat(row["scheduled_at"])
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            next_ep = {
                **dict(row),
                "is_overdue": now_utc >= dt.astimezone(timezone.utc),
            }
            break
        except Exception:
            continue

    data = fetch_channel_analytics(video_ids=video_ids)
    total_likes = sum(v.get("likes", 0) for v in (data.get("videos") or {}).values())
    total_comments = sum(v.get("comments", 0) for v in (data.get("videos") or {}).values())
    total_series_views = sum(v.get("views", 0) for v in (data.get("videos") or {}).values())
    # YouTube channel statistics.videoCount excludes private videos; report exact uploaded total too.
    posted_total = len(video_ids)
    playlist_item_total = sum(int(p.get("item_count") or 0) for p in (data.get("playlists") or []))
    return {
        **data,
        "posted_episodes_total": posted_total,
        "playlist_items_total": playlist_item_total,
        "total_series_views": total_series_views,
        "total_series_likes": total_likes,
        "total_series_comments": total_comments,
        "next_scheduled_episode": next_ep,
    }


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
        start_date=req.start_date,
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


class VisibilityReq(BaseModel):
    privacy_status: str


@router.patch("/series/{series_id}/visibility")
def set_series_visibility(series_id: str, req: VisibilityReq):
    try:
        s = youtube_store.update_series_visibility(series_id, req.privacy_status)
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
