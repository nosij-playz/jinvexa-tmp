"""Platform Admin BFF API routes for Scheduled YouTube Series (App container)."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import requests
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from App.jinvexa.security import get_admin_user

router = APIRouter(prefix="/api/v1/jinvexa/admin/youtube", tags=["jinvexa-admin-youtube"])

CONNECTORS_YT = os.getenv("CONNECTORS_SERVICE_URL", "http://connectors:8002").rstrip("/") + "/jinvexa/youtube"
VECTORS_BASE = os.getenv("VECTORS_SERVICE_URL", "http://vectors:8004").rstrip("/") + "/jinvexa"
CONNECTORS_BASE = os.getenv("CONNECTORS_SERVICE_URL", "http://connectors:8002").rstrip("/") + "/jinvexa"


def _handle(resp: requests.Response) -> Any:
    if resp.status_code >= 400:
        detail: Any = resp.text
        try:
            body = resp.json()
            detail = body.get("detail", detail)
        except Exception:
            pass
        raise HTTPException(status_code=resp.status_code, detail=detail)
    return resp.json()


def _extract_upload_text(filename: str, raw: bytes) -> str:
    if not raw:
        return ""
    ext = (os.path.splitext(filename or "")[1] or "").lower()
    if ext in (".txt", ".md", ".csv", ".json"):
        return raw.decode("utf-8", errors="ignore").strip()
    if ext == ".pdf":
        try:
            import fitz  # PyMuPDF
            doc = fitz.open(stream=raw, filetype="pdf")
            return "\n\n".join(page.get_text("text") for page in doc).strip()
        except Exception:
            return raw.decode("utf-8", errors="ignore").strip()
    if ext == ".docx":
        try:
            import io
            from docx import Document
            doc = Document(io.BytesIO(raw))
            return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip()).strip()
        except Exception:
            return raw.decode("utf-8", errors="ignore").strip()
    return raw.decode("utf-8", errors="ignore").strip()


class RejectBody(BaseModel):
    reason: str = ""


class ChatBody(BaseModel):
    question: str
    top_k: int = 5


class PlaylistBody(BaseModel):
    title: str
    description: str = ""
    privacy_status: str = "public"


@router.post("/playlists")
async def create_yt_playlist(req: PlaylistBody, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.post(f"{CONNECTORS_YT}/playlists", json=req.model_dump(), timeout=20)))


@router.delete("/playlists/{playlist_id}")
async def delete_yt_playlist(playlist_id: str, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.delete(f"{CONNECTORS_YT}/playlists/{playlist_id}", timeout=20)))


@router.get("/credentials-status")
async def yt_credentials_status(_admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.get(f"{CONNECTORS_YT}/credentials-status", timeout=10)))


@router.get("/analytics")
async def yt_analytics(_admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.get(f"{CONNECTORS_YT}/analytics", timeout=20)))


@router.get("/series")
async def list_yt_series(_admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.get(f"{CONNECTORS_YT}/series", timeout=15)))


@router.post("/series")
async def create_yt_series(
    title: str = Form(...),
    category: str = Form("General"),
    playlist_id: str = Form(""),
    daily_publish_time: str = Form("18:30"),
    start_date: str = Form(""),
    voice_pref: str = Form("auto"),
    privacy_status: str = Form("public"),
    requested_lessons: Optional[str] = Form(None),
    content_text: str = Form(""),
    file: Optional[UploadFile] = File(None),
    admin: Dict[str, Any] = Depends(get_admin_user),
):
    filename = ""
    extracted = (content_text or "").strip()
    if file is not None and file.filename:
        filename = file.filename
        raw = await file.read()
        file_text = _extract_upload_text(filename, raw)
        if file_text:
            extracted = f"{extracted}\n\n{file_text}".strip() if extracted else file_text
    if not extracted:
        raise HTTPException(status_code=400, detail="Provide either a document file or source text content.")

    req_n: Optional[int] = None
    if requested_lessons and requested_lessons.strip():
        try:
            req_n = max(5, min(15, int(requested_lessons.strip())))
        except ValueError:
            raise HTTPException(status_code=400, detail="Lesson count must be a number between 5 and 15.")

    payload = {
        "title": title.strip(),
        "content": extracted,
        "filename": filename,
        "category": category.strip() or "General",
        "playlist_id": playlist_id.strip(),
        "daily_publish_time": daily_publish_time.strip() or "18:30",
        "start_date": start_date.strip(),
        "voice_pref": voice_pref.strip() or "auto",
        "privacy_status": privacy_status.strip() or "private",
        "requested_lessons": req_n,
        "created_by": admin.get("username", "platform-admin"),
        "generate_intro_video": True,
    }

    def _create_and_index():
        created = _handle(requests.post(f"{CONNECTORS_YT}/series", json=payload, timeout=300))
        try:
            requests.post(
                f"{VECTORS_BASE}/ingest",
                json={
                    "doc_id": created["id"],
                    "title": created.get("title", title),
                    "content": extracted,
                    "metadata": {"category": category, "type": "youtube_series", "status": created.get("status", "")},
                },
                timeout=60,
            )
        except Exception:
            pass
        return created

    return await run_in_threadpool(_create_and_index)


@router.get("/series/{series_id}")
async def get_yt_series(series_id: str, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.get(f"{CONNECTORS_YT}/series/{series_id}", timeout=15)))


@router.post("/series/{series_id}/audit")
async def audit_yt_series(series_id: str, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.post(f"{CONNECTORS_YT}/series/{series_id}/audit", timeout=30)))


@router.post("/series/{series_id}/approve")
async def approve_yt_series(series_id: str, admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(
        lambda: _handle(
            requests.post(
                f"{CONNECTORS_YT}/series/{series_id}/approve",
                json={"approved_by": admin.get("username", "platform-admin")},
                timeout=180,
            )
        )
    )


class VisibilityBody(BaseModel):
    privacy_status: str


@router.patch("/series/{series_id}/visibility")
async def update_yt_series_visibility(series_id: str, req: VisibilityBody, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(
        lambda: _handle(
            requests.patch(
                f"{CONNECTORS_YT}/series/{series_id}/visibility",
                json={"privacy_status": req.privacy_status},
                timeout=60,
            )
        )
    )


@router.post("/series/{series_id}/reject")
async def reject_yt_series(series_id: str, req: RejectBody, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(
        lambda: _handle(requests.post(f"{CONNECTORS_YT}/series/{series_id}/reject", json={"reason": req.reason}, timeout=15))
    )


@router.delete("/series/{series_id}")
async def delete_yt_series(series_id: str, delete_youtube: bool = False, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(
        lambda: _handle(
            requests.delete(
                f"{CONNECTORS_YT}/series/{series_id}",
                params={"delete_youtube": str(delete_youtube).lower()},
                timeout=60 if delete_youtube else 20,
            )
        )
    )


@router.post("/series/{series_id}/episodes/{ep_id}/publish")
async def publish_yt_episode(series_id: str, ep_id: str, _admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(
        lambda: _handle(requests.post(f"{CONNECTORS_YT}/series/{series_id}/episodes/{ep_id}/publish", timeout=300))
    )


@router.get("/series/{series_id}/episodes/{ep_id}/video")
async def stream_yt_episode_video(series_id: str, ep_id: str, _admin: Dict[str, Any] = Depends(get_admin_user)):
    def _get():
        r = requests.get(f"{CONNECTORS_YT}/series/{series_id}/episodes/{ep_id}/video", timeout=60)
        if r.status_code != 200:
            raise HTTPException(status_code=r.status_code, detail="Video not available yet")
        return r.content
    return Response(content=await run_in_threadpool(_get), media_type="video/mp4")


@router.get("/series/{series_id}/episodes/{ep_id}/captions")
async def stream_yt_episode_captions(series_id: str, ep_id: str, _admin: Dict[str, Any] = Depends(get_admin_user)):
    def _get():
        r = requests.get(f"{CONNECTORS_YT}/series/{series_id}/episodes/{ep_id}/captions", timeout=20)
        if r.status_code != 200:
            raise HTTPException(status_code=r.status_code, detail="Captions not available yet")
        return r.content
    return Response(content=await run_in_threadpool(_get), media_type="text/vtt")


@router.post("/series/{series_id}/chat")
async def ask_ai_yt_series(series_id: str, req: ChatBody, _admin: Dict[str, Any] = Depends(get_admin_user)):
    """RAG-grounded Ask AI assistant over the YouTube series document, planned scripts & quality report."""
    def _run():
        series = _handle(requests.get(f"{CONNECTORS_YT}/series/{series_id}", timeout=15))
        retrieved = []
        try:
            qr = requests.post(
                f"{VECTORS_BASE}/query",
                json={"doc_id": series_id, "question": req.question.strip(), "top_k": req.top_k},
                timeout=60,
            )
            if qr.status_code == 200:
                retrieved = qr.json().get("results", [])
        except Exception:
            pass

        passages = "\n\n".join(
            f"[Excerpt {i+1} | score {r.get('score', 0):.2f}]\n{r.get('text', '')}"
            for i, r in enumerate(retrieved)
        ) or (series.get("document_content", "")[:2500])

        def _ep_label(ep: Dict[str, Any]) -> str:
            return "Intro" if ep.get("is_intro") else f"Lesson {ep.get('episode_number')}"

        ep_summary = "\n".join(
            f"- {_ep_label(e)} ({e['status']}): {e['title']}"
            for e in series.get("episodes", [])
        )
        qr_info = series.get("quality_report") or {}
        prompt = (
            f"Series Title: {series['title']}\n"
            f"Status: {series['status']} | Daily Publish Time: {series['daily_publish_time']} IST | Theme: {series.get('theme_name')}\n"
            f"Quality Score: {qr_info.get('score', 'N/A')} | Auto-rejected: {series.get('auto_rejected')}\n"
            f"Planned Episodes:\n{ep_summary}\n\n"
            f"Source Passages:\n{passages}\n\n"
            f"Admin Question: {req.question.strip()}\n"
            "Answer clearly in markdown, grounded strictly in the series details and source passages above."
        )
        # Reuse Connectors LLM chat via direct settings from Vault inside App
        try:
            from App.vault_client import vault_client
            cfg = vault_client.get_secret("jinvexa/llm")
            for base, key in (
                (cfg.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"), cfg.get("NVIDIA_API_KEY", "")),
                (cfg.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"), cfg.get("GROQ_API_KEY", "")),
            ):
                if not key:
                    continue
                lr = requests.post(
                    f"{base.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={
                        "model": cfg.get("MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"),
                        "messages": [
                            {"role": "system", "content": "You are Jinvexa's YouTube Series quality & curriculum assistant."},
                            {"role": "user", "content": prompt},
                        ],
                        "temperature": 0.2,
                        "max_tokens": 900,
                    },
                    timeout=60,
                )
                if lr.status_code < 400:
                    return {
                        "answer": lr.json()["choices"][0]["message"]["content"].strip(),
                        "sources": retrieved,
                    }
        except Exception:
            pass
        return {
            "answer": (
                f"**{series['title']}** (`{series['status']}` · {series['planned_lesson_count']} lessons + Intro)\n\n"
                f"**Daily time:** {series['daily_publish_time']} IST · **Quality score:** {qr_info.get('score', 'N/A')}\n\n"
                f"**Episodes:**\n{ep_summary}"
            ),
            "sources": retrieved,
        }

    return await run_in_threadpool(_run)


@router.post("/dispatch-due")
async def trigger_dispatch_due(_admin: Dict[str, Any] = Depends(get_admin_user)):
    return await run_in_threadpool(lambda: _handle(requests.post(f"{CONNECTORS_YT}/dispatch-due", timeout=300)))
