"""Reusable, idempotent Free-to-Start Catalog importer for Jinvexa.

Reads all JSON course batches in /data/catalog/*.json (or a passed directory) and:
1. Saves every Markdown lesson (.txt) into FILES (/files/jinvexa/lessons/text)
2. Synthesizes real Edge-TTS .mp3 audio via Connectors (/jinvexa/tts) into FILES/jinvexa/audio/
3. Saves manifest.json into Connectors -> FILES (/jinvexa/files/manifests/{session_id})
4. Saves assignment JSON into Connectors -> FILES (/jinvexa/assignments)
5. Upserts the shared catalog session (session_id="catalog_<slug>", user_id="1") in PostgreSQL
"""

import json
import sys
from datetime import datetime
from pathlib import Path

import requests

FILES_URL = "http://files:8003"
CONNECTORS_URL = "http://connectors:8002"
PRODUCT = "jinvexa"
SYSTEM_USER_ID = "1"


def safe_stem(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text).strip("_")[:60] or "lesson"


def write_lesson_text(filename: str, content: str) -> str:
    r = requests.post(
        f"{FILES_URL}/files/{PRODUCT}/lessons/text",
        json={"filename": filename, "content": content},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["path"]


def audio_exists(filename: str) -> str:
    try:
        r = requests.head(f"{FILES_URL}/files/{PRODUCT}/audio/{filename}", timeout=10)
        if r.status_code == 200:
            return f"{PRODUCT}/audio/{filename}"
    except Exception:
        pass
    return ""


def synthesize_audio(text: str, gender: str, filename: str) -> str:
    existing = audio_exists(filename)
    if existing:
        return existing
    for attempt in range(2):
        try:
            r = requests.post(
                f"{CONNECTORS_URL}/{PRODUCT}/tts",
                json={"text": text, "gender": gender or "female", "filename": filename},
                timeout=90,
            )
            if r.status_code == 200:
                return r.json()["file_path"]
            print(f"    [WARN] TTS attempt {attempt+1} HTTP {r.status_code}: {r.text[:120]}", flush=True)
        except Exception as exc:
            print(f"    [WARN] TTS attempt {attempt+1} failed for {filename}: {exc}", flush=True)
    return ""


def fetch_cover_image(topic: str, filename_stem: str) -> str:
    try:
        r = requests.post(
            f"{CONNECTORS_URL}/{PRODUCT}/images/fetch",
            json={"topic": topic, "filename": filename_stem},
            timeout=25,
        )
        if r.status_code == 200:
            data = r.json()
            print(f"  [IMG ] {data.get('filename')} ({data.get('source')})", flush=True)
            return data.get("file_path", "")
    except Exception as exc:
        print(f"  [WARN] Cover image fetch skipped for {filename_stem}: {exc}", flush=True)
    return ""


def upsert_session(course: dict, session_id: str, manifest: list, cover_image: str = "") -> None:
    now = datetime.utcnow().isoformat()
    learning_plan = {
        "main_topic": course["main_topic"],
        "goal": course.get("goal", ""),
        "estimated_time_hours": course.get("estimated_time_hours", 0),
        "roadmap": course.get("roadmap", []),
    }
    concepts = {
        "main_topic": course["main_topic"],
        "subtopics": [n.get("name", k) for k, n in (course.get("knowledge_graph", {}).get("nodes", {})).items()],
        "domain": course.get("category", "General"),
        "difficulty": course.get("level", "beginner"),
        "keywords": course.get("tags", []),
    }
    metadata = {
        "is_free_catalog": True,
        "course_slug": course["course_slug"],
        "category": course.get("category", "General"),
        "level": course.get("level", "beginner"),
        "tags": course.get("tags", []),
        "total_lessons": len(manifest),
        "audio_lesson_count": sum(1 for m in manifest if m.get("audio_file")),
        "cover_image": cover_image,
        "imported_at": now,
    }
    payload = {
        "session": {
            "session_id": session_id,
            "user_id": SYSTEM_USER_ID,
            "mode": course.get("mode", "goal"),
            "created_at": now,
            "last_accessed": now,
            "conversation_history": [],
            "extracted_data": None,
            "concepts": concepts,
            "knowledge_graph": course.get("knowledge_graph"),
            "gap_analysis": None,
            "learning_plan": learning_plan,
            "user_profile": None,
            "metadata": metadata,
        }
    }
    # Check if session already exists; update or create via Connectors
    check = requests.get(f"{CONNECTORS_URL}/{PRODUCT}/sessions/{session_id}", timeout=20)
    if check.status_code == 200:
        r = requests.put(f"{CONNECTORS_URL}/{PRODUCT}/sessions/{session_id}", json=payload, timeout=30)
    else:
        r = requests.post(
            f"{CONNECTORS_URL}/{PRODUCT}/sessions",
            json={
                "user_id": SYSTEM_USER_ID,
                "mode": course.get("mode", "goal"),
                "session_id": session_id,
                "concepts": concepts,
                "knowledge_graph": course.get("knowledge_graph"),
                "learning_plan": learning_plan,
                "metadata": metadata,
            },
            timeout=30,
        )
        if r.status_code == 422 or r.status_code >= 400:
            # Fallback: PUT directly via update endpoint
            r = requests.put(f"{CONNECTORS_URL}/{PRODUCT}/sessions/{session_id}", json=payload, timeout=30)
    r.raise_for_status()


def save_manifest(session_id: str, manifest: list, main_topic: str) -> None:
    r = requests.post(
        f"{CONNECTORS_URL}/{PRODUCT}/files/manifests/{session_id}",
        json={"manifest": manifest, "main_topic": main_topic},
        timeout=30,
    )
    r.raise_for_status()


def save_assignment(course: dict, session_id: str) -> str:
    asgn = course.get("assignment") or {}
    if not asgn:
        return ""
    aid = f"assign_{session_id}_v1"
    mcqs = asgn.get("mcq", [])
    writtens = asgn.get("written", [])
    doc = {
        "assignment_id": aid,
        "session_id": session_id,
        "user_id": SYSTEM_USER_ID,
        "difficulty": asgn.get("difficulty", course.get("level", "beginner")),
        "total_questions": len(mcqs) + len(writtens),
        "generated_at": datetime.utcnow().isoformat(),
        "questions": {
            "mcq": mcqs,
            "written": writtens,
        },
    }
    r = requests.post(f"{CONNECTORS_URL}/{PRODUCT}/assignments", json={"assignment": doc}, timeout=30)
    r.raise_for_status()
    return aid


def import_file(path: Path) -> None:
    courses = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(courses, dict):
        courses = [courses]
    for course in courses:
        slug = course["course_slug"]
        sid = f"catalog_{slug}"
        print(f"\n=== Importing: {course['main_topic']} ({sid}) ===", flush=True)
        manifest = []
        for idx, lesson in enumerate(course.get("lessons", []), start=1):
            stem = safe_stem(lesson["topic"])
            txt_name = f"{sid}_{idx:02d}_{stem}.txt"
            txt_path = write_lesson_text(txt_name, lesson["markdown_content"])
            print(f"  [TEXT] {txt_name}", flush=True)

            audio_path = ""
            ctype = lesson.get("content_type", "text")
            script = (lesson.get("audio_script") or "").strip()
            if ctype in ("female_voice", "male_voice") and len(script) > 10:
                gender = lesson.get("gender") or ("female" if ctype == "female_voice" else "male")
                mp3_name = f"{sid}_{idx:02d}_{stem}_{gender}.mp3"
                # Use concise narration if Edge-TTS is slow, preserving clean spoken sentences
                audio_path = synthesize_audio(script[:1200], gender, mp3_name)
                if audio_path:
                    print(f"  [MP3 ] {mp3_name} -> {audio_path}", flush=True)
                else:
                    print(f"  [SKIP] {mp3_name} (TTS unavailable; markdown lesson imported)", flush=True)

            manifest.append({
                "order": lesson.get("order", idx),
                "phase": lesson.get("phase", ""),
                "phase_number": lesson.get("phase_number", 1),
                "topic": lesson["topic"],
                "content_type": ctype,
                "gender": lesson.get("gender", "female"),
                "duration_minutes": lesson.get("duration_minutes", 8),
                "text_file": txt_path,
                "audio_file": audio_path,
            })

        cover_image = fetch_cover_image(course["main_topic"], f"cover_{sid}")
        upsert_session(course, sid, manifest, cover_image=cover_image)
        save_manifest(sid, manifest, course["main_topic"])
        aid = save_assignment(course, sid)
        audio_cnt = sum(1 for m in manifest if m["audio_file"])
        print(f"  [DONE] {len(manifest)} lessons ({audio_cnt} audio), assignment={aid}", flush=True)


if __name__ == "__main__":
    import time
    for _ in range(25):
        try:
            if requests.get(f"{CONNECTORS_URL}/health", timeout=5).status_code == 200:
                break
        except Exception:
            pass
        time.sleep(2)
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/catalog")
    files = sorted(folder.glob("batch_*.json"))
    print(f"Found {len(files)} catalog batch file(s) in {folder}", flush=True)
    for f in files:
        import_file(f)
    print("\nALL CATALOG BATCHES IMPORTED SUCCESSFULLY!", flush=True)
