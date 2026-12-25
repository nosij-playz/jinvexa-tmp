"""YouTube Data API v3 resumable uploader with playlist insertion & private-by-default safety.

OAuth credentials are loaded from paths configured via environment variables:
  - YOUTUBE_CLIENT_SECRET_PATH (default: /app/secrets/youtube/client_secret.json)
  - YOUTUBE_TOKEN_PATH         (default: /app/secrets/youtube/token.json)

Note: `selfDeclaredMadeForKids` is intentionally omitted so creators set audience
declarations accurately inside YouTube Studio.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from Connectors.vault_client import vault_client

logger = logging.getLogger("Connectors.jinvexa.youtube_uploader")

SCOPES = ["https://www.googleapis.com/auth/youtube"]
VAULT_SECRET_PATH = "jinvexa/youtube"
DEFAULT_CLIENT_SECRET = Path(os.getenv("YOUTUBE_CLIENT_SECRET_PATH", "/app/secrets/youtube/client_secret.json"))
DEFAULT_TOKEN_PATH = Path(os.getenv("YOUTUBE_TOKEN_PATH", "/app/secrets/youtube/token.json"))


def _read_vault_youtube_secret() -> Dict[str, Any]:
    try:
        return vault_client.get_secret(VAULT_SECRET_PATH, cache_ttl=10) or {}
    except Exception:
        return {}


def youtube_credentials_status() -> Dict[str, Any]:
    sec = _read_vault_youtube_secret()
    vault_client_ok = bool(sec.get("client_secret_json"))
    vault_token_ok = bool(sec.get("token_json"))
    file_client_ok = DEFAULT_CLIENT_SECRET.exists()
    file_token_ok = DEFAULT_TOKEN_PATH.exists()
    try:
        import googleapiclient.discovery  # noqa: F401
        libs_ok = True
    except ImportError:
        libs_ok = False
    return {
        "configured": bool(libs_ok and (vault_token_ok or file_token_ok)),
        "libs_installed": libs_ok,
        "source": "vault" if vault_token_ok else ("file" if file_token_ok else "none"),
        "vault_client_secret_present": vault_client_ok,
        "vault_token_present": vault_token_ok,
        "client_secret_present": vault_client_ok or file_client_ok,
        "token_present": vault_token_ok or file_token_ok,
    }


def _build_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    sec = _read_vault_youtube_secret()
    token_raw = sec.get("token_json")
    source = "vault"

    if token_raw:
        token_info = json.loads(token_raw) if isinstance(token_raw, str) else dict(token_raw)
        creds = Credentials.from_authorized_user_info(token_info, SCOPES)
    elif DEFAULT_TOKEN_PATH.exists():
        source = "file"
        creds = Credentials.from_authorized_user_file(str(DEFAULT_TOKEN_PATH), SCOPES)
    else:
        raise FileNotFoundError(
            "YouTube OAuth token not found in Vault (jinvexa/youtube) or at YOUTUBE_TOKEN_PATH."
        )

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        refreshed_json = creds.to_json()
        if source == "vault":
            updated = dict(sec)
            updated["token_json"] = refreshed_json
            vault_client.put_secret(VAULT_SECRET_PATH, updated)
        else:
            DEFAULT_TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
            DEFAULT_TOKEN_PATH.write_text(refreshed_json, encoding="utf-8")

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


def fetch_channel_analytics(video_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Fetch live YouTube channel stats, playlists, and per-video view/like/comment counts."""
    status = youtube_credentials_status()
    if not status["configured"]:
        return {"configured": False, "channel": None, "playlists": [], "videos": {}}
    try:
        yt = _build_service()
        ch_res = yt.channels().list(part="snippet,statistics,status", mine=True).execute()
        ch_items = ch_res.get("items") or []
        channel = None
        if ch_items:
            c = ch_items[0]
            stats = c.get("statistics") or {}
            snip = c.get("snippet") or {}
            channel = {
                "id": c.get("id", ""),
                "title": snip.get("title", "Jinvexa"),
                "custom_url": snip.get("customUrl", ""),
                "url": f"https://www.youtube.com/{snip.get('customUrl')}" if snip.get("customUrl") else f"https://www.youtube.com/channel/{c.get('id', '')}",
                "thumbnail": ((snip.get("thumbnails") or {}).get("default") or {}).get("url", ""),
                "subscribers": int(stats.get("subscriberCount") or 0),
                "views": int(stats.get("viewCount") or 0),
                "videos": int(stats.get("videoCount") or 0),
            }

        pl_res = yt.playlists().list(part="snippet,status,contentDetails", mine=True, maxResults=50).execute()
        playlists = [
            {
                "id": p["id"],
                "title": p["snippet"]["title"],
                "privacy": (p.get("status") or {}).get("privacyStatus", "public"),
                "item_count": int((p.get("contentDetails") or {}).get("itemCount") or 0),
            }
            for p in (pl_res.get("items") or [])
        ]

        video_stats: Dict[str, Dict[str, Any]] = {}
        clean_ids = [v.strip() for v in (video_ids or []) if v and v.strip()]
        for i in range(0, len(clean_ids), 50):
            batch = clean_ids[i:i + 50]
            vres = yt.videos().list(part="statistics,status", id=",".join(batch)).execute()
            for v in (vres.get("items") or []):
                st = v.get("statistics") or {}
                video_stats[v["id"]] = {
                    "views": int(st.get("viewCount") or 0),
                    "likes": int(st.get("likeCount") or 0),
                    "comments": int(st.get("commentCount") or 0),
                    "privacy": (v.get("status") or {}).get("privacyStatus", "private"),
                }

        return {
            "configured": True,
            "channel": channel,
            "playlists": playlists,
            "videos": video_stats,
        }
    except Exception as exc:
        logger.warning("Failed to fetch YouTube analytics: %s", exc)
        return {"configured": True, "error": str(exc), "channel": None, "playlists": [], "videos": {}}


def create_youtube_playlist(title: str, description: str = "", privacy_status: str = "public") -> Dict[str, Any]:
    """Create a new YouTube playlist and return its id and metadata."""
    status = youtube_credentials_status()
    if not status["configured"]:
        return {"created": False, "configured": False, "error": "YouTube OAuth credentials not configured."}
    vis = (privacy_status or "public").strip().lower()
    if vis not in {"public", "unlisted", "private"}:
        vis = "public"
    try:
        yt = _build_service()
        p = yt.playlists().insert(
            part="snippet,status",
            body={
                "snippet": {"title": (title or "Jinvexa Course").strip()[:140], "description": (description or "").strip()[:4900], "defaultLanguage": "en"},
                "status": {"privacyStatus": vis},
            },
        ).execute()
        return {
            "created": True,
            "id": p["id"],
            "title": p["snippet"]["title"],
            "privacy": vis,
            "url": f"https://www.youtube.com/playlist?list={p['id']}",
        }
    except Exception as exc:
        logger.warning("Failed to create YouTube playlist %s: %s", title, exc)
        return {"created": False, "error": str(exc)}


def update_youtube_video_privacy(video_id: str, privacy_status: str) -> Dict[str, Any]:
    """Update visibility (public | unlisted | private) of an already-uploaded YouTube video."""
    vid = (video_id or "").strip()
    vis = (privacy_status or "public").strip().lower()
    if vis not in {"public", "unlisted", "private"}:
        vis = "public"
    if not vid:
        return {"updated": False, "video_id": vid, "error": "Empty video_id"}
    status = youtube_credentials_status()
    if not status["configured"]:
        return {"updated": False, "configured": False, "video_id": vid, "error": "YouTube OAuth not configured."}
    try:
        yt = _build_service()
        yt.videos().update(
            part="status",
            body={"id": vid, "status": {"privacyStatus": vis}},
        ).execute()
        return {"updated": True, "video_id": vid, "privacy_status": vis}
    except Exception as exc:
        logger.warning("Failed to update privacy for %s: %s", vid, exc)
        return {"updated": False, "video_id": vid, "error": str(exc)}


def update_youtube_playlist_privacy(playlist_id: str, title: str, privacy_status: str) -> Dict[str, Any]:
    """Update visibility (public | unlisted | private) of a YouTube playlist."""
    pid = (playlist_id or "").strip()
    vis = (privacy_status or "public").strip().lower()
    if vis not in {"public", "unlisted", "private"}:
        vis = "public"
    if not pid:
        return {"updated": False, "error": "Empty playlist_id"}
    try:
        yt = _build_service()
        yt.playlists().update(
            part="snippet,status",
            body={
                "id": pid,
                "snippet": {"title": (title or "Jinvexa Series").strip()[:140]},
                "status": {"privacyStatus": vis},
            },
        ).execute()
        return {"updated": True, "id": pid, "privacy_status": vis}
    except Exception as exc:
        logger.warning("Failed to update playlist privacy for %s: %s", pid, exc)
        return {"updated": False, "error": str(exc)}


def delete_youtube_playlist(playlist_id: str) -> Dict[str, Any]:
    """Delete a YouTube playlist by ID."""
    pid = (playlist_id or "").strip()
    if not pid:
        return {"deleted": False, "error": "Empty playlist_id"}
    status = youtube_credentials_status()
    if not status["configured"]:
        return {"deleted": False, "configured": False, "error": "YouTube OAuth credentials not configured."}
    try:
        yt = _build_service()
        yt.playlists().delete(id=pid).execute()
        return {"deleted": True, "id": pid}
    except Exception as exc:
        logger.warning("Failed to delete YouTube playlist %s: %s", pid, exc)
        return {"deleted": False, "id": pid, "error": str(exc)}
