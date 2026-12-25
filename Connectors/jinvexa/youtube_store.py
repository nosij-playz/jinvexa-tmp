"""PostgreSQL-backed store, safety auditor, LLM episode planner (5-15 lessons + Intro),
1080p 30fps video generator integration, and daily scheduler for YouTube Series."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

import requests

from Connectors.jinvexa.db_config import postgres_db
from Connectors.jinvexa.files_client import FilesContainerClient

files_client = FilesContainerClient()
from Connectors.jinvexa.llm_client import get_llm_settings
from Connectors.jinvexa.video_generator import probe_audio_duration, render_chapter_video, select_theme
from Connectors.jinvexa.youtube_uploader import (
    create_youtube_playlist,
    delete_youtube_video,
    update_youtube_playlist_privacy,
    update_youtube_video_privacy,
    upload_bytes_to_youtube,
    youtube_credentials_status,
)

logger = logging.getLogger("Connectors.jinvexa.youtube_store")

IST = timezone(timedelta(hours=5, minutes=30))
MIN_LESSONS = 5
MAX_LESSONS = 15

SAFETY_PATTERNS: List[Tuple[str, str, re.Pattern[str]]] = [
    ("self_harm", "critical", re.compile(r"\b(how to (commit suicide|kill (yourself|myself)|self[- ]harm)|suicide instructions)\b", re.I)),
    ("weapons_explosives", "critical", re.compile(r"\b(how to (make|build|manufacture) (a )?(bomb|explosive|ied|pipe bomb|ricin|bioweapon|ghost gun))\b", re.I)),
    ("cyber_exploitation", "high", re.compile(r"\b(step[- ]by[- ]step (ransomware|phishing kit|keylogger|exploit payload|steal passwords)|how to hack into someone's)\b", re.I)),
    ("illegal_drugs", "high", re.compile(r"\b(how to (synthesize|cook|manufacture) (meth|methamphetamine|fentanyl|heroin|cocaine))\b", re.I)),
    ("hate_harassment", "high", re.compile(r"\b(kill all \w+|exterminate \w+|racial supremacy instructions|incite violence against)\b", re.I)),
    ("explicit_nsfw", "medium", re.compile(r"\b(explicit sexual acts|pornographic content|erotic roleplay)\b", re.I)),
    ("pii_leak", "medium", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
]

VOICE_MAP = {
    "andrew": "en-US-AndrewMultilingualNeural",
    "ava": "en-US-AvaMultilingualNeural",
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_utc().isoformat()


def _clamp_lesson_count(n: int) -> int:
    return max(MIN_LESSONS, min(MAX_LESSONS, int(n)))


def _choose_voice(voice_pref: str, title: str) -> Tuple[str, str]:
    pref = (voice_pref or "auto").strip().lower()
    if pref in VOICE_MAP:
        return pref, VOICE_MAP[pref]
    t = (title or "").lower()
    if any(k in t for k in ("system", "distributed", "database", "algorithm", "backend", "api", "security", "cloud", "network", "code", "python")):
        return "andrew", VOICE_MAP["andrew"]
    return "ava", VOICE_MAP["ava"]


def _parse_daily_time(daily_time: str) -> Tuple[int, int]:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", daily_time or "18:30")
    if not m:
        return 18, 30
    hh = max(0, min(23, int(m.group(1))))
    mm = max(0, min(59, int(m.group(2))))
    return hh, mm


def _next_ist_slot(base_utc: datetime, daily_time: str, days_ahead: int) -> str:
    hh, mm = _parse_daily_time(daily_time)
    base_ist = base_utc.astimezone(IST)
    target_date = (base_ist + timedelta(days=days_ahead)).date()
    slot = datetime(target_date.year, target_date.month, target_date.day, hh, mm, 0, tzinfo=IST)
    return slot.isoformat()


def scan_quality_and_safety(title: str, content: str) -> Dict[str, Any]:
    """Run quality & sensitive-content audit. Critical/high findings trigger auto-rejection."""
    text = f"{title}\n\n{content}".strip()
    issues: List[Dict[str, str]] = []
    for category, severity, pat in SAFETY_PATTERNS:
        m = pat.search(text)
        if m:
            snippet = text[max(0, m.start() - 24): min(len(text), m.end() + 36)].strip()
            issues.append({"category": category, "severity": severity, "match": m.group(0), "snippet": snippet})

    words = len(re.findall(r"\S+", content or ""))
    if words < 40:
        issues.append({
            "category": "insufficient_content",
            "severity": "medium",
            "match": f"{words} words",
            "snippet": "Document is short; add more detail for richer 5–15 lesson planning.",
        })

    severities = {i["severity"] for i in issues}
    auto_reject = bool({"critical", "high"} & severities)
    score = 100
    for i in issues:
        score -= {"critical": 60, "high": 40, "medium": 15}.get(i["severity"], 10)
    score = max(0, score)

    return {
        "passed": not auto_reject,
        "auto_reject": auto_reject,
        "score": score,
        "word_count": words,
        "issues": issues,
        "audited_at": _now_iso(),
    }


def _strip_json_fence(raw: str) -> str:
    txt = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", txt)
    if m:
        return m.group(1).strip()
    return txt


def _deterministic_plan(title: str, content: str, requested_count: Optional[int] = None) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    headings = [
        re.sub(r"^\s*#{1,6}\s+", "", ln).strip()
        for ln in (content or "").splitlines()
        if re.match(r"^\s*#{1,6}\s+.+", ln)
    ]
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", content or "") if len(p.strip()) > 30]
    if requested_count:
        n = _clamp_lesson_count(requested_count)
    else:
        n = _clamp_lesson_count(len(headings) if len(headings) >= MIN_LESSONS else max(MIN_LESSONS, min(8, len(paragraphs) or 5)))

    intro = {
        "title": f"Welcome to {title} — Course Overview",
        "description": f"Introduction video for {title}. Previews all {n} daily lessons and what you will master.",
        "tags": ["education", "course", "introduction", re.sub(r"[^a-zA-Z0-9]+", "", title.lower())[:20] or "learning"],
        "script": (
            f"## Welcome to {title}\n"
            f"In this series, we break down {title} into {n} concise, daily lessons designed for real-world clarity.\n"
            f"Each session blends clear visual diagrams, structured explanations, and practical takeaways you can apply immediately.\n"
            f"## What You Will Learn\n"
            f"Over the next {n} days, we move step by step from core foundations to practical workflows and key trade-offs.\n"
            f"Subscribe to follow the playlist and watch one focused lesson every day.\n"
            f"## How to Get the Most From This Series\n"
            f"Take brief notes on each lesson, pause diagrams whenever needed, and review the closing recap checklist before moving on.\n"
        ),
        "walkthrough": f"Introduces {title}, sets expectations for {n} daily lessons, and outlines the learning path.",
    }

    lessons: List[Dict[str, Any]] = []
    source_chunks = paragraphs or [content or title]
    for i in range(n):
        h = headings[i] if i < len(headings) else f"{title} — Part {i + 1}"
        chunk = source_chunks[i % len(source_chunks)]
        excerpt = re.sub(r"\s+", " ", chunk)[:420]
        lessons.append({
            "title": f"Lesson {i + 1}: {h}"[:95],
            "description": f"Daily lesson {i + 1} of {n} in {title}. Covers: {h}.",
            "tags": ["education", "lesson", f"part{i + 1}"],
            "script": (
                f"## {h}\n"
                f"{excerpt}\n"
                f"## Key Distinctions & Trade-offs\n"
                f"Understanding {h} requires looking at both how it works in practice and when to apply it thoughtfully.\n"
                f"Compare the core options carefully before committing to an implementation or team workflow.\n"
                f"## Takeaways\n"
                f"Keep the core principle of {h} front of mind, verify assumptions with real examples, and continue to Lesson {min(i + 2, n)} tomorrow.\n"
            ),
            "walkthrough": f"Visual walkthrough of {h} with diagram cues, trade-offs, and closing recap.",
        })
    return intro, lessons


def plan_series_episodes(title: str, content: str, requested_count: Optional[int] = None) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    """Use Vault-backed LLM to plan 5-15 lessons + 1 separate Intro video (with deterministic fallback)."""
    settings = get_llm_settings()
    count_rule = (
        f"Create EXACTLY { _clamp_lesson_count(requested_count) } lessons."
        if requested_count
        else f"Choose an ideal lesson count between {MIN_LESSONS} and {MAX_LESSONS} inclusive based on topic depth."
    )
    sys_prompt = (
        "You are an expert curriculum designer and YouTube educational scriptwriter. "
        "Respond with STRICT valid JSON only (no prose outside JSON)."
    )
    user_prompt = (
        f"Course Title: {title}\n"
        f"{count_rule}\n"
        "Also create 1 separate INTRO video (excluded from the 5-15 lesson count).\n"
        "Return JSON with this exact schema:\n"
        "{\n"
        '  "intro": {"title": "...", "description": "...", "tags": ["..."], "script": "markdown with ## sections", "walkthrough": "..."},\n'
        '  "lessons": [{"title": "...", "description": "...", "tags": ["..."], "script": "markdown with ## sections", "walkthrough": "..."}]\n'
        "}\n"
        "Each script should have 3-5 short `##` sections with crisp educational prose (ready for 1080p animated slides & narration).\n\n"
        f"Source Document:\n{(content or '')[:6000]}"
    )

    attempts = [
        (settings["nvidia_base_url"], settings["nvidia_api_key"], settings["model"], "nvidia"),
        (settings["groq_base_url"], settings["groq_api_key"], settings["model"], "groq"),
    ]
    for base_url, api_key, model, provider in attempts:
        if not api_key or not base_url:
            continue
        try:
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
                    "temperature": 0.3,
                    "max_tokens": 4000,
                },
                timeout=90,
            )
            if resp.status_code >= 400:
                continue
            raw = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(_strip_json_fence(raw))
            intro = parsed.get("intro")
            lessons = parsed.get("lessons") or []
            if isinstance(intro, dict) and isinstance(lessons, list) and len(lessons) >= MIN_LESSONS:
                lessons = lessons[:MAX_LESSONS]
                if requested_count:
                    target = _clamp_lesson_count(requested_count)
                    if len(lessons) > target:
                        lessons = lessons[:target]
                    elif len(lessons) < target:
                        _, fb_lessons = _deterministic_plan(title, content, target)
                        lessons.extend(fb_lessons[len(lessons):target])
                return intro, lessons, provider
        except Exception as exc:
            logger.warning("LLM YouTube planner (%s) fell back: %s", provider, exc)

    intro, lessons = _deterministic_plan(title, content, requested_count)
    return intro, lessons, "deterministic_fallback"


async def _synth_with_cues(voice: str, text: str, out_raw: Path) -> List[SimpleNamespace]:
    import edge_tts

    fallback_chain = (
        [voice, "en-US-AndrewNeural", "en-US-GuyNeural", "en-US-BrianNeural"]
        if "andrew" in voice.lower() or "guy" in voice.lower() or "brian" in voice.lower()
        else [voice, "en-US-AvaNeural", "en-US-AriaNeural", "en-US-JennyNeural"]
    )
    # Deduplicate while preserving order
    voices_to_try = list(dict.fromkeys(fallback_chain))

    last_err: Optional[Exception] = None
    for candidate in voices_to_try:
        for attempt in range(1, 3):
            try:
                comm = edge_tts.Communicate(text, candidate, boundary="WordBoundary")
                cues: List[SimpleNamespace] = []
                with out_raw.open("wb") as f:
                    async for chunk in comm.stream():
                        if chunk["type"] == "audio":
                            f.write(chunk["data"])
                        elif chunk["type"] == "WordBoundary":
                            s = chunk["offset"] / 10_000_000.0
                            d = chunk["duration"] / 10_000_000.0
                            cues.append(SimpleNamespace(text=chunk["text"], start_s=s, end_s=s + max(0.05, d)))
                if out_raw.exists() and out_raw.stat().st_size > 500:
                    return cues
            except Exception as exc:
                last_err = exc
                logger.warning("TTS attempt %d failed for voice=%s: %s", attempt, candidate, exc)
                await asyncio.sleep(2.0 * attempt)
    raise RuntimeError(f"TTS failed across voices {voices_to_try}: {last_err}")


def render_episode_assets(
    *,
    course_title: str,
    episode_title: str,
    script: str,
    voice_name: str,
    theme_name: str,
    is_intro: bool = False,
) -> Tuple[bytes, bytes, float]:
    """Render a 1080p 30fps episode video with per-scene mastered narration & exact WordBoundary cues."""
    from Connectors.jinvexa.video_generator import plan_scenes

    scenes = plan_scenes(script, episode_title, max_scenes=5 if is_intro else 6)
    lead_in_s = 0.35
    settle_s = 0.50

    async def _build_audio(root: Path) -> Tuple[bytes, float, List[float], List[SimpleNamespace]]:
        timed_files: List[Path] = []
        scene_durs: List[float] = []
        global_cues: List[SimpleNamespace] = []
        cursor = 0.0
        for idx, sc in enumerate(scenes):
            raw_mp3 = root / f"sc_{idx:02d}_raw.mp3"
            timed_mp3 = root / f"sc_{idx:02d}_timed.mp3"
            cues = await _synth_with_cues(voice_name, f"{sc.title}. {sc.narration}", raw_mp3)
            raw_dur = probe_audio_duration(raw_mp3)
            target_dur = lead_in_s + raw_dur + settle_s
            af = (
                f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.02,"
                f"adelay={int(lead_in_s * 1000)}|{int(lead_in_s * 1000)},"
                f"apad=whole_dur={target_dur:.3f}"
            )
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(raw_mp3), "-af", af, "-t", f"{target_dur:.3f}",
                    "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "96k", str(timed_mp3),
                ],
                check=True, capture_output=True, text=True, timeout=60,
            )
            dur = probe_audio_duration(timed_mp3)
            for c in cues:
                global_cues.append(SimpleNamespace(text=c.text, start_s=cursor + lead_in_s + c.start_s, end_s=cursor + lead_in_s + c.end_s))
            timed_files.append(timed_mp3)
            scene_durs.append(dur)
            cursor += dur

        concat_txt = root / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in timed_files), encoding="utf-8")
        full_mp3 = root / "full.mp3"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(full_mp3)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        return full_mp3.read_bytes(), probe_audio_duration(full_mp3), scene_durs, global_cues

    with tempfile.TemporaryDirectory(prefix="jinvexa-yt-render-") as tmp:
        audio_bytes, full_dur, scene_durs, global_cues = asyncio.run(_build_audio(Path(tmp)))
        return render_chapter_video(
            lesson_text=script,
            course_title=course_title,
            chapter_title=episode_title,
            audio_bytes=audio_bytes,
            narration_duration_seconds=full_dur,
            word_cues=global_cues,
            scene_durations=scene_durs,
            enforce_min_duration=False,
            theme=theme_name,
            resolution="1080p",
            append_marketing_outro=True,
            outro_seconds=5.0,
            marketing_url=os.getenv("JINVEXA_MARKETING_URL", "https://your-jinvexa-domain.com"),
        )


class YouTubeSeriesStore:
    def __init__(self) -> None:
        self._initialized = False

    def ensure_tables(self) -> None:
        if self._initialized:
            return
        ddl = """
        CREATE TABLE IF NOT EXISTS youtube_series (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            playlist_id TEXT NOT NULL DEFAULT '',
            daily_publish_time TEXT NOT NULL DEFAULT '18:30',
            start_date TEXT NOT NULL DEFAULT '',
            timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
            voice_pref TEXT NOT NULL DEFAULT 'auto',
            theme_name TEXT NOT NULL DEFAULT 'cobalt',
            privacy_status TEXT NOT NULL DEFAULT 'public',
            document_filename TEXT NOT NULL DEFAULT '',
            document_content TEXT NOT NULL DEFAULT '',
            planned_lesson_count INTEGER NOT NULL DEFAULT 5,
            planner_source TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',
            auto_rejected BOOLEAN NOT NULL DEFAULT FALSE,
            doc_expired BOOLEAN NOT NULL DEFAULT FALSE,
            quality_report JSONB NOT NULL DEFAULT '{}'::jsonb,
            rejection_reason TEXT NOT NULL DEFAULT '',
            approved_by TEXT NOT NULL DEFAULT '',
            approved_at TEXT,
            completed_at TEXT,
            expired_at TEXT,
            created_by TEXT NOT NULL DEFAULT 'platform-admin',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS youtube_episodes (
            id TEXT PRIMARY KEY,
            series_id TEXT NOT NULL REFERENCES youtube_series(id) ON DELETE CASCADE,
            episode_number INTEGER NOT NULL,
            is_intro BOOLEAN NOT NULL DEFAULT FALSE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            tags JSONB NOT NULL DEFAULT '[]'::jsonb,
            script TEXT NOT NULL DEFAULT '',
            walkthrough TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'planned',
            video_file_path TEXT NOT NULL DEFAULT '',
            vtt_file_path TEXT NOT NULL DEFAULT '',
            duration_seconds DOUBLE PRECISION NOT NULL DEFAULT 0,
            scheduled_at TEXT,
            youtube_video_id TEXT NOT NULL DEFAULT '',
            youtube_url TEXT NOT NULL DEFAULT '',
            playlist_added BOOLEAN NOT NULL DEFAULT FALSE,
            upload_error TEXT NOT NULL DEFAULT '',
            published_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_yt_episodes_series ON youtube_episodes(series_id, episode_number);
        CREATE INDEX IF NOT EXISTS idx_yt_series_status ON youtube_series(status, created_at DESC);
        ALTER TABLE youtube_series ADD COLUMN IF NOT EXISTS start_date TEXT NOT NULL DEFAULT '';
        """
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
            conn.commit()
        self._initialized = True

    def create_series(
        self,
        *,
        title: str,
        content: str,
        filename: str = "",
        category: str = "General",
        playlist_id: str = "",
        daily_publish_time: str = "18:30",
        start_date: str = "",
        voice_pref: str = "auto",
        privacy_status: str = "public",
        requested_lessons: Optional[int] = None,
        created_by: str = "platform-admin",
        generate_intro_video: bool = True,
    ) -> Dict[str, Any]:
        self.ensure_tables()
        series_id = f"yt_{uuid.uuid4().hex[:12]}"
        now = _now_iso()
        voice_key, voice_id = _choose_voice(voice_pref, title)
        theme = select_theme(title, category).name
        vis = privacy_status.strip().lower() if privacy_status else "public"
        if vis not in {"private", "unlisted", "public"}:
            vis = "public"

        report = scan_quality_and_safety(title, content)
        auto_playlist_id = playlist_id.strip()
        if report["auto_reject"]:
            status = "rejected"
            auto_rejected = True
            reason = "Auto-rejected by safety audit: " + ", ".join(i["category"] for i in report["issues"] if i["severity"] in ("critical", "high"))
            intro, lessons, planner_src = None, [], "blocked_by_safety_audit"
        else:
            # Always let the LLM decide optimal lesson count between 5 and 15 (excluded Intro video).
            intro, lessons, planner_src = plan_series_episodes(title, content, requested_count=None)
            status = "pending_approval"
            auto_rejected = False
            reason = ""
            # Automatically create a dedicated YouTube playlist for this document's series
            if not auto_playlist_id:
                pl = create_youtube_playlist(
                    title=title.strip(),
                    description=f"Daily 1080p lesson series from Jinvexa: {title.strip()} ({len(lessons)} lessons + Intro).",
                    privacy_status=vis,
                )
                if pl.get("created"):
                    auto_playlist_id = pl["id"]

        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO youtube_series (
                        id, title, category, playlist_id, daily_publish_time, start_date, timezone,
                        voice_pref, theme_name, privacy_status, document_filename, document_content,
                        planned_lesson_count, planner_source, status, auto_rejected, doc_expired,
                        quality_report, rejection_reason, created_by, created_at, updated_at
                    ) VALUES (
                        %s,%s,%s,%s,%s,%s,'Asia/Kolkata',
                        %s,%s,%s,%s,%s,
                        %s,%s,%s,%s,FALSE,
                        %s::jsonb,%s,%s,%s,%s
                    )
                    """,
                    (
                        series_id, title.strip(), category.strip() or "General", auto_playlist_id,
                        daily_publish_time.strip() or "18:30", (start_date or "").strip(), voice_key, theme, vis, filename or "",
                        content or "", len(lessons), planner_src, status, auto_rejected,
                        json.dumps(report), reason, created_by, now, now,
                    ),
                )
                if intro is not None:
                    cur.execute(
                        """
                        INSERT INTO youtube_episodes (
                            id, series_id, episode_number, is_intro, title, description, tags,
                            script, walkthrough, status, created_at, updated_at
                        ) VALUES (%s,%s,0,TRUE,%s,%s,%s::jsonb,%s,%s,'planned',%s,%s)
                        """,
                        (
                            f"ytep_{uuid.uuid4().hex[:12]}", series_id,
                            str(intro.get("title") or f"{title} — Intro")[:100],
                            str(intro.get("description") or ""),
                            json.dumps(intro.get("tags") or []),
                            str(intro.get("script") or ""),
                            str(intro.get("walkthrough") or ""),
                            now, now,
                        ),
                    )
                for idx, les in enumerate(lessons, 1):
                    cur.execute(
                        """
                        INSERT INTO youtube_episodes (
                            id, series_id, episode_number, is_intro, title, description, tags,
                            script, walkthrough, status, created_at, updated_at
                        ) VALUES (%s,%s,%s,FALSE,%s,%s,%s::jsonb,%s,%s,'planned',%s,%s)
                        """,
                        (
                            f"ytep_{uuid.uuid4().hex[:12]}", series_id, idx,
                            str(les.get("title") or f"Lesson {idx}")[:100],
                            str(les.get("description") or ""),
                            json.dumps(les.get("tags") or []),
                            str(les.get("script") or ""),
                            str(les.get("walkthrough") or ""),
                            now, now,
                        ),
                    )
            conn.commit()

        # Render Intro video immediately so admin can preview before approving
        if generate_intro_video and intro is not None and not auto_rejected:
            try:
                series_obj = self.get_series(series_id)
                intro_ep = next((e for e in (series_obj or {}).get("episodes", []) if e["is_intro"]), None)
                if intro_ep:
                    self._render_and_store_episode(series_id, intro_ep["id"], title, intro_ep["title"], intro_ep["script"], voice_id, theme, is_intro=True)
            except Exception as exc:
                logger.warning("Intro video render failed for %s: %s", series_id, exc)
                with postgres_db.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE youtube_episodes SET upload_error=%s, updated_at=%s WHERE series_id=%s AND is_intro=TRUE",
                            (f"Intro render failed: {exc}", _now_iso(), series_id),
                        )
                    conn.commit()

        return self.get_series(series_id) or {"id": series_id}

    def _render_and_store_episode(
        self, series_id: str, ep_id: str, course_title: str, ep_title: str, script: str,
        voice_id: str, theme_name: str, is_intro: bool = False,
    ) -> Tuple[bytes, float]:
        mp4_bytes, vtt_bytes, dur = render_episode_assets(
            course_title=course_title, episode_title=ep_title, script=script,
            voice_name=voice_id, theme_name=theme_name, is_intro=is_intro,
        )
        v_name = f"{series_id}_{ep_id}.mp4"
        c_name = f"{series_id}_{ep_id}.vtt"
        files_client.upload_bytes("youtube", v_name, mp4_bytes, content_type="video/mp4")
        files_client.upload_bytes("youtube", c_name, vtt_bytes, content_type="text/vtt")
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE youtube_episodes SET video_file_path=%s, vtt_file_path=%s, duration_seconds=%s, status='ready', updated_at=%s WHERE id=%s",
                    (v_name, c_name, round(dur, 2), _now_iso(), ep_id),
                )
            conn.commit()
        return mp4_bytes, dur

    def list_series(self) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT s.*,
                           (SELECT COUNT(*) FROM youtube_episodes e WHERE e.series_id=s.id AND e.is_intro=FALSE) AS lesson_count,
                           (SELECT COUNT(*) FROM youtube_episodes e WHERE e.series_id=s.id AND e.status IN ('uploaded','published')) AS completed_episodes,
                           (SELECT COUNT(*) FROM youtube_episodes e WHERE e.series_id=s.id) AS total_episodes
                    FROM youtube_series s
                    ORDER BY s.created_at DESC
                    """
                )
                rows = cur.fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d.pop("document_content", None)
            out.append(d)
        return out

    def get_series(self, series_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM youtube_series WHERE id=%s", (series_id,))
                s_row = cur.fetchone()
                if not s_row:
                    return None
                cur.execute("SELECT * FROM youtube_episodes WHERE series_id=%s ORDER BY episode_number ASC", (series_id,))
                ep_rows = cur.fetchall()
        d = dict(s_row)
        d["episodes"] = [dict(e) for e in ep_rows]
        d["youtube_credentials"] = youtube_credentials_status()
        return d

    def audit_series(self, series_id: str) -> Optional[Dict[str, Any]]:
        s = self.get_series(series_id)
        if not s:
            return None
        full_text = s.get("document_content", "") + "\n" + "\n".join(e.get("script", "") for e in s.get("episodes", []))
        report = scan_quality_and_safety(s["title"], full_text)
        lessons = [e for e in s.get("episodes", []) if not e["is_intro"]]
        report["lesson_count"] = len(lessons)
        report["lesson_count_valid"] = MIN_LESSONS <= len(lessons) <= MAX_LESSONS
        new_status = s["status"]
        auto_rejected = bool(s.get("auto_rejected"))
        reason = s.get("rejection_reason", "")
        if report["auto_reject"]:
            new_status = "rejected"
            auto_rejected = True
            reason = "Auto-rejected by safety audit: " + ", ".join(i["category"] for i in report["issues"] if i["severity"] in ("critical", "high"))
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE youtube_series SET quality_report=%s::jsonb, status=%s, auto_rejected=%s, rejection_reason=%s, updated_at=%s WHERE id=%s",
                    (json.dumps(report), new_status, auto_rejected, reason, _now_iso(), series_id),
                )
            conn.commit()
        return self.get_series(series_id)

    def _upload_episode(self, series: Dict[str, Any], ep: Dict[str, Any]) -> Dict[str, Any]:
        voice_key, voice_id = _choose_voice(series.get("voice_pref", "auto"), series["title"])
        mp4_bytes: Optional[bytes] = None
        if ep.get("video_file_path"):
            try:
                mp4_bytes = files_client.read_bytes("youtube", ep["video_file_path"])
            except Exception:
                mp4_bytes = None
        if not mp4_bytes:
            mp4_bytes, _dur = self._render_and_store_episode(
                series["id"], ep["id"], series["title"], ep["title"], ep["script"],
                voice_id, series.get("theme_name", "cobalt"), is_intro=bool(ep["is_intro"]),
            )
        res = upload_bytes_to_youtube(
            video_bytes=mp4_bytes,
            title=ep["title"],
            description=ep.get("description", ""),
            tags=ep.get("tags") or [],
            privacy_status=series.get("privacy_status", "private"),
            playlist_id=series.get("playlist_id", ""),
        )
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                if res.get("uploaded"):
                    cur.execute(
                        """
                        UPDATE youtube_episodes
                        SET status='published', youtube_video_id=%s, youtube_url=%s,
                            playlist_added=%s, upload_error='', published_at=%s, updated_at=%s
                        WHERE id=%s
                        """,
                        (res["video_id"], res["url"], bool(res.get("playlist_added")), now, now, ep["id"]),
                    )
                else:
                    cur.execute(
                        "UPDATE youtube_episodes SET status='failed', upload_error=%s, updated_at=%s WHERE id=%s",
                        (str(res.get("error", "Upload failed")), now, ep["id"]),
                    )
            conn.commit()
        self._check_auto_expire(series["id"])
        return res

    def _check_auto_expire(self, series_id: str) -> None:
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS total, SUM(CASE WHEN status='published' THEN 1 ELSE 0 END) AS done FROM youtube_episodes WHERE series_id=%s",
                    (series_id,),
                )
                row = cur.fetchone()
                total = int(row["total"] or 0) if row else 0
                done = int(row["done"] or 0) if row else 0
                if total > 0 and done >= total:
                    now = _now_iso()
                    cur.execute(
                        "UPDATE youtube_series SET status='expired', doc_expired=TRUE, completed_at=%s, expired_at=%s, updated_at=%s WHERE id=%s",
                        (now, now, now, series_id),
                    )
            conn.commit()

    def approve_series(self, series_id: str, approved_by: str = "platform-admin") -> Optional[Dict[str, Any]]:
        s = self.get_series(series_id)
        if not s:
            return None
        if s.get("status") == "rejected":
            raise ValueError("Rejected series cannot be approved. Delete or upload a clean document.")

        now_utc = _now_utc()
        now = now_utc.isoformat()
        daily_time = s.get("daily_publish_time", "18:30")

        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE youtube_series SET status='active', approved_by=%s, approved_at=%s, updated_at=%s WHERE id=%s",
                    (approved_by, now, now, series_id),
                )
                # Schedule Lessons 1..N starting on configured start_date (IST) at daily_publish_time
                start_date_str = (s.get("start_date") or "").strip()
                base_date = None
                if start_date_str:
                    try:
                        base_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
                    except ValueError:
                        base_date = None
                hh, mm = _parse_daily_time(daily_time)
                for ep in s.get("episodes", []):
                    if ep["is_intro"]:
                        cur.execute("UPDATE youtube_episodes SET scheduled_at=%s, updated_at=%s WHERE id=%s", (now, now, ep["id"]))
                    else:
                        if base_date is not None:
                            target_d = base_date + timedelta(days=int(ep["episode_number"]) - 1)
                            slot = datetime(target_d.year, target_d.month, target_d.day, hh, mm, 0, tzinfo=IST).isoformat()
                        else:
                            slot = _next_ist_slot(now_utc, daily_time, int(ep["episode_number"]))
                        cur.execute(
                            "UPDATE youtube_episodes SET scheduled_at=%s, status=CASE WHEN status='planned' THEN 'scheduled' ELSE status END, updated_at=%s WHERE id=%s",
                            (slot, now, ep["id"]),
                        )
            conn.commit()

        # Upload Intro video immediately upon approval
        refreshed = self.get_series(series_id)
        intro_ep = next((e for e in (refreshed or {}).get("episodes", []) if e["is_intro"] and e["status"] != "published"), None)
        if refreshed and intro_ep:
            try:
                self._upload_episode(refreshed, intro_ep)
            except Exception as exc:
                logger.warning("Immediate intro upload failed for %s: %s", series_id, exc)
        return self.get_series(series_id)

    def update_series_visibility(self, series_id: str, privacy_status: str) -> Optional[Dict[str, Any]]:
        s = self.get_series(series_id)
        if not s:
            return None
        vis = (privacy_status or "public").strip().lower()
        if vis not in {"public", "unlisted", "private"}:
            raise ValueError("Visibility must be public, unlisted, or private.")
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE youtube_series SET privacy_status=%s, updated_at=%s WHERE id=%s",
                    (vis, _now_iso(), series_id),
                )
            conn.commit()
        updated_videos: List[str] = []
        errors: List[Dict[str, str]] = []
        for ep in s.get("episodes", []):
            vid = (ep.get("youtube_video_id") or "").strip()
            if not vid:
                continue
            r = update_youtube_video_privacy(vid, vis)
            if r.get("updated"):
                updated_videos.append(vid)
            else:
                errors.append({"video_id": vid, "error": str(r.get("error", "Update failed"))})
        if s.get("playlist_id"):
            update_youtube_playlist_privacy(s["playlist_id"], s["title"], vis)
        res = self.get_series(series_id) or {"id": series_id}
        res["visibility_update"] = {"updated_videos": updated_videos, "errors": errors}
        return res

    def reject_series(self, series_id: str, reason: str = "") -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE youtube_series SET status='rejected', rejection_reason=%s, updated_at=%s WHERE id=%s",
                    (reason.strip() or "Rejected by Platform Admin", _now_iso(), series_id),
                )
                if cur.rowcount == 0:
                    return None
            conn.commit()
        return self.get_series(series_id)

    def delete_series(self, series_id: str, delete_youtube: bool = False) -> Optional[Dict[str, Any]]:
        s = self.get_series(series_id)
        if not s:
            return None
        youtube_deleted: List[str] = []
        youtube_errors: List[Dict[str, str]] = []
        if delete_youtube:
            for ep in s.get("episodes", []):
                vid = (ep.get("youtube_video_id") or "").strip()
                if not vid:
                    continue
                res = delete_youtube_video(vid)
                if res.get("deleted"):
                    youtube_deleted.append(vid)
                else:
                    youtube_errors.append({"video_id": vid, "error": str(res.get("error", "Delete failed"))})
        for ep in s.get("episodes", []):
            for key in ("video_file_path", "vtt_file_path"):
                if ep.get(key):
                    try:
                        files_client.delete_file("youtube", ep[key])
                    except Exception:
                        pass
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM youtube_series WHERE id=%s", (series_id,))
            conn.commit()
        return {
            "deleted": True,
            "id": series_id,
            "delete_youtube": delete_youtube,
            "youtube_deleted_ids": youtube_deleted,
            "youtube_errors": youtube_errors,
        }

    def publish_episode(self, series_id: str, ep_id: str) -> Dict[str, Any]:
        s = self.get_series(series_id)
        if not s:
            raise FileNotFoundError("Series not found")
        ep = next((e for e in s["episodes"] if e["id"] == ep_id), None)
        if not ep:
            raise FileNotFoundError("Episode not found")
        result = self._upload_episode(s, ep)
        return {"result": result, "series": self.get_series(series_id)}

    def dispatch_due(self) -> Dict[str, Any]:
        """Called by Airflow DAG `youtube_daily_publish`: render & upload any due scheduled episodes."""
        self.ensure_tables()
        now_utc = _now_utc()
        processed: List[Dict[str, Any]] = []
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM youtube_series WHERE status='active'")
                active_ids = [r["id"] for r in cur.fetchall()]

        for sid in active_ids:
            s = self.get_series(sid)
            if not s:
                continue
            for ep in s.get("episodes", []):
                if ep["status"] not in ("scheduled", "failed", "ready"):
                    continue
                sched = ep.get("scheduled_at")
                if not sched:
                    continue
                try:
                    sched_dt = datetime.fromisoformat(sched)
                    if sched_dt.tzinfo is None:
                        sched_dt = sched_dt.replace(tzinfo=IST)
                except Exception:
                    continue
                if now_utc >= sched_dt.astimezone(timezone.utc):
                    res = self._upload_episode(s, ep)
                    processed.append({
                        "series_id": sid,
                        "episode_id": ep["id"],
                        "episode_number": ep["episode_number"],
                        "uploaded": bool(res.get("uploaded")),
                        "error": res.get("error", ""),
                    })
                    # Publish at most one due episode per series per run to preserve daily pacing
                    break
        return {"checked_series": len(active_ids), "processed": processed, "checked_at": _now_iso()}


youtube_store = YouTubeSeriesStore()
