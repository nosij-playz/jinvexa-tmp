"""YouTube Data API v3 resumable uploader with playlist insertion & private-by-default safety.

OAuth credentials are loaded from paths configured via environment variables:
  - YOUTUBE_CLIENT_SECRET_PATH (default: /app/secrets/youtube/client_secret.json)
  - YOUTUBE_TOKEN_PATH         (default: /app/secrets/youtube/token.json)

Note: `selfDeclaredMadeForKids` is intentionally omitted so creators set audience
declarations accurately inside YouTube Studio.
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Connectors.jinvexa.youtube_uploader")

SCOPES = ["https://www.googleapis.com/auth/youtube"]
DEFAULT_CLIENT_SECRET = Path(os.getenv("YOUTUBE_CLIENT_SECRET_PATH", "/app/secrets/youtube/client_secret.json"))
DEFAULT_TOKEN_PATH = Path(os.getenv("YOUTUBE_TOKEN_PATH", "/app/secrets/youtube/token.json"))


def youtube_credentials_status() -> Dict[str, Any]:
    client_ok = DEFAULT_CLIENT_SECRET.exists()
    token_ok = DEFAULT_TOKEN_PATH.exists()
    try:
        import googleapiclient.discovery  # noqa: F401
        libs_ok = True
    except ImportError:
        libs_ok = False
    return {
        "configured": bool(libs_ok and token_ok),
        "libs_installed": libs_ok,
        "client_secret_present": client_ok,
        "token_present": token_ok,
        "client_secret_path": str(DEFAULT_CLIENT_SECRET),
        "token_path": str(DEFAULT_TOKEN_PATH),
    }


def _build_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    if not DEFAULT_TOKEN_PATH.exists():
        raise FileNotFoundError(
            f"YouTube OAuth token not found at {DEFAULT_TOKEN_PATH}. "
            "Complete the one-time OAuth sign-in to generate token.json."
        )
    creds = Credentials.from_authorized_user_file(str(DEFAULT_TOKEN_PATH), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        DEFAULT_TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    if not creds or not creds.valid:
        raise RuntimeError("YouTube OAuth credentials are invalid or expired without refresh token.")
    return build("youtube", "v3", credentials=creds)


def upload_bytes_to_youtube(
    *,
    video_bytes: bytes,
    title: str,
    description: str = "",
    tags: Optional[List[str]] = None,
    category_id: str = "27",
    privacy_status: str = "private",
    playlist_id: str = "",
    thumbnail_bytes: Optional[bytes] = None,
) -> Dict[str, Any]:
    """Upload MP4 bytes to YouTube and optionally insert into a playlist.

    Defaults to `privacy_status='private'`. Never auto-publishes publicly unless
    explicitly configured by the Platform Admin.
    """
    status = youtube_credentials_status()
    if not status["configured"]:
        return {
            "uploaded": False,
            "configured": False,
            "error": (
                "YouTube Data API credentials are not configured on the server yet. "
                "Place token.json at YOUTUBE_TOKEN_PATH to enable live uploads."
            ),
            "credentials_status": status,
        }

    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    allowed_privacy = {"private", "unlisted", "public"}
    vis = privacy_status.strip().lower() if privacy_status else "private"
    if vis not in allowed_privacy:
        vis = "private"

    youtube = _build_service()
    clean_title = (title or "Jinvexa Lesson").strip()[:100]
    clean_tags = [str(t).strip()[:30] for t in (tags or []) if str(t).strip()][:15]

    with tempfile.TemporaryDirectory(prefix="jinvexa-yt-upload-") as tmp:
        mp4_path = Path(tmp) / "video.mp4"
        mp4_path.write_bytes(video_bytes)

        body = {
            "snippet": {
                "title": clean_title,
                "description": (description or "").strip()[:4900],
                "tags": clean_tags,
                "categoryId": str(category_id or "27"),
            },
            "status": {
                "privacyStatus": vis,
            },
        }
        media = MediaFileUpload(
            str(mp4_path),
            mimetype="video/mp4",
            chunksize=8 * 1024 * 1024,
            resumable=True,
        )
        req = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
            notifySubscribers=False,
        )

        response = None
        retries = 0
        while response is None:
            try:
                _st, response = req.next_chunk()
            except HttpError as err:
                if err.resp.status in (429, 500, 502, 503, 504) and retries < 4:
                    retries += 1
                    logger.warning("Transient YouTube upload error (%s), retry %d/4", err.resp.status, retries)
                    time.sleep(5 * retries)
                    continue
                raise

        video_id = response["id"]
        url = f"https://www.youtube.com/watch?v={video_id}"

        playlist_added = False
        playlist_error = ""
        if playlist_id and playlist_id.strip():
            try:
                youtube.playlistItems().insert(
                    part="snippet",
                    body={
                        "snippet": {
                            "playlistId": playlist_id.strip(),
                            "resourceId": {
                                "kind": "youtube#video",
                                "videoId": video_id,
                            },
                        }
                    },
                ).execute()
                playlist_added = True
            except Exception as exc:
                playlist_error = str(exc)
                logger.warning("Uploaded %s but playlist insert failed: %s", video_id, exc)

        thumbnail_uploaded = False
        if thumbnail_bytes:
            try:
                thumb_path = Path(tmp) / "thumb.png"
                thumb_path.write_bytes(thumbnail_bytes)
                youtube.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumb_path)),
                ).execute()
                thumbnail_uploaded = True
            except Exception as exc:
                logger.warning("Thumbnail upload skipped for %s: %s", video_id, exc)

        return {
            "uploaded": True,
            "configured": True,
            "video_id": video_id,
            "url": url,
            "privacy_status": vis,
            "playlist_id": playlist_id.strip(),
            "playlist_added": playlist_added,
            "playlist_error": playlist_error,
            "thumbnail_uploaded": thumbnail_uploaded,
        }


def delete_youtube_video(video_id: str) -> Dict[str, Any]:
    """Delete an uploaded video from YouTube via YouTube Data API v3."""
    vid = (video_id or "").strip()
    if not vid:
        return {"deleted": False, "video_id": vid, "error": "Empty video_id"}
    status = youtube_credentials_status()
    if not status["configured"]:
        return {
            "deleted": False,
            "configured": False,
            "video_id": vid,
            "error": "YouTube OAuth credentials not configured on the server.",
        }
    try:
        youtube = _build_service()
        youtube.videos().delete(id=vid).execute()
        return {"deleted": True, "configured": True, "video_id": vid}
    except Exception as exc:
        logger.warning("Failed to delete YouTube video %s: %s", vid, exc)
        return {"deleted": False, "configured": True, "video_id": vid, "error": str(exc)}
