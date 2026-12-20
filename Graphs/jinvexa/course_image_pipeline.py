"""Airflow DAG 4: Fetch course cover image, check sensitivity & similarity, retry up to 3x if rejected."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Set

from airflow import DAG
from airflow.operators.python import PythonOperator

from jinvexa.common import api_get, api_post, api_put, record_dag_run, utc_now_iso

MAX_ATTEMPTS = 3

# Strict sensitivity blocklist for image titles/sources
IMAGE_SENSITIVITY_BLOCKLIST = (
    "nude", "nudity", "naked", "nsfw", "porn", "erotic", "sexy", "bikini", "lingerie",
    "blood", "gore", "corpse", "dead", "murder", "kill", "weapon", "gun", "rifle",
    "bomb", "explosion", "terrorist", "war", "combat", "military", "army", "soldier",
    "violent", "violence", "drug", "cocaine", "heroin", "self-harm", "suicide",
    "hate", "nazi", "swastika", "extremist", "horror", "injury", "wound",
)

# Domain synonym clusters for topic-to-image similarity scoring
TOPIC_SYNONYMS: Dict[str, Set[str]] = {
    "docker": {"container", "shipping", "port", "terminal", "cargo", "ship", "docker"},
    "container": {"container", "shipping", "port", "terminal", "cargo", "docker"},
    "kubernetes": {"network", "switch", "cable", "rack", "server", "data", "center", "datacenter", "cloud", "cluster"},
    "k8s": {"network", "switch", "cable", "rack", "server", "data", "center", "datacenter"},
    "rag": {"server", "data", "center", "datacenter", "rack", "cern", "database", "network", "fiber"},
    "vector": {"server", "data", "center", "datacenter", "rack", "supercomputer", "database"},
    "database": {"server", "data", "center", "datacenter", "rack", "cern"},
    "prompt": {"laptop", "coding", "code", "programming", "computer", "developer", "screen", "unsplash"},
    "llm": {"laptop", "coding", "code", "programming", "supercomputer", "server", "datacenter", "computer"},
    "fine": {"supercomputer", "cluster", "gpu", "cray", "server", "data", "nasa", "taiwania"},
    "tuning": {"supercomputer", "cluster", "gpu", "cray", "server", "data", "nasa", "taiwania"},
    "agent": {"robot", "robotic", "arm", "kuka", "technology", "automation", "exhibition", "ai"},
    "robot": {"robot", "robotic", "arm", "kuka", "technology", "automation"},
    "api": {"data", "center", "server", "laptop", "coding", "code", "network", "computer"},
    "rest": {"data", "center", "server", "laptop", "coding", "code", "network", "computer"},
    "security": {"server", "data", "center", "network", "lock", "firewall", "datacenter", "laptop", "coding"},
    "cloud": {"data", "center", "server", "network", "rack", "datacenter", "switch"},
    "python": {"laptop", "coding", "code", "programming", "computer", "developer"},
}


def _tokenize(text: str) -> Set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(w) >= 2}


def check_image_sensitivity(source: str, size_bytes: int, mime_type: str) -> Dict[str, Any]:
    """Check candidate image for NSFW/violent/inappropriate content & file validity."""
    issues: List[str] = []
    slow = (source or "").lower()

    for bad in IMAGE_SENSITIVITY_BLOCKLIST:
        if re.search(rf"\b{re.escape(bad)}\b", slow):
            issues.append(f"Sensitive/blocked term in image source: '{bad}'")

    if mime_type not in ("image/jpeg", "image/png", "image/webp"):
        issues.append(f"Unsupported or non-photo MIME type: '{mime_type}'")

    if size_bytes < 15000:
        issues.append(f"Image file too small/low quality ({size_bytes} bytes; minimum 15000).")

    passed = len(issues) == 0
    return {
        "passed": passed,
        "status": "passed" if passed else "failed",
        "score": 100 if passed else 0,
        "issues": issues,
    }


def check_image_similarity(topic: str, source: str, sha256: str, seen_hashes: Set[str]) -> Dict[str, Any]:
    """Score topic-to-image relevance and check visual uniqueness."""
    topic_tokens = _tokenize(topic)
    source_tokens = _tokenize(source)

    # Expand expected tokens using domain synonym map
    expected_tokens = set(topic_tokens)
    for tok in topic_tokens:
        if tok in TOPIC_SYNONYMS:
            expected_tokens |= TOPIC_SYNONYMS[tok]

    overlap = expected_tokens & source_tokens
    if expected_tokens:
        raw_ratio = len(overlap) / max(1, min(len(topic_tokens), 3))
        similarity_score = min(100, int(round(raw_ratio * 100)))
    else:
        similarity_score = 50

    issues: List[str] = []
    is_duplicate = bool(sha256 and sha256 in seen_hashes)
    if is_duplicate:
        issues.append("Duplicate image hash already used by another attempt/course.")
        similarity_score = max(0, similarity_score - 35)

    # Require at least one matching domain/topic token (score >= 30) and not duplicate
    passed = similarity_score >= 30 and not is_duplicate
    if similarity_score < 30:
        issues.append(f"Low topic similarity score ({similarity_score}/100) for source '{source}'.")

    return {
        "passed": passed,
        "status": "passed" if passed else "failed",
        "score": similarity_score,
        "matched_tokens": sorted(overlap),
        "is_duplicate": is_duplicate,
        "issues": issues,
    }


def run_course_image_pipeline(**context):
    conf = (context.get("dag_run") and context["dag_run"].conf) or {}
    session_id = conf.get("session_id")
    topic = conf.get("topic")
    max_attempts = int(conf.get("max_attempts") or MAX_ATTEMPTS)
    triggered_by = conf.get("triggered_by", "airflow")
    dag_run_id = context["dag_run"].run_id if context.get("dag_run") else "manual"

    if not session_id:
        raise ValueError("session_id is required in dag_run.conf")

    # Fetch course session to get topic & existing metadata
    sess_resp = api_get(f"/sessions/{session_id}")
    session = sess_resp.get("session") or sess_resp
    if not topic:
        plan = session.get("learning_plan") or {}
        concepts = session.get("concepts") or {}
        topic = plan.get("main_topic") or concepts.get("main_topic") or "Technology Course"

    exclude_sources: List[str] = list(conf.get("exclude_sources") or [])
    seen_hashes: Set[str] = set()
    attempts: List[Dict[str, Any]] = []
    chosen: Dict[str, Any] | None = None
    best_candidate: Dict[str, Any] | None = None

    for attempt in range(max_attempts):
        # Step 1: Fetch candidate image from Connectors -> FILES
        fetched = api_post(
            "/images/fetch",
            {
                "topic": topic,
                "filename": f"cover_{session_id}",
                "attempt": attempt,
                "exclude_sources": exclude_sources,
            },
        )
        source = fetched.get("source", "")
        mime_type = fetched.get("mime_type") or fetched.get("content_type") or "image/jpeg"
        size_bytes = int(fetched.get("size_bytes") or fetched.get("size") or 0)
        sha256 = fetched.get("sha256", "")

        # Step 2: Check sensitivity
        sensitivity = check_image_sensitivity(source=source, size_bytes=size_bytes, mime_type=mime_type)

        # Step 3: Check topic similarity & uniqueness
        similarity = check_image_similarity(topic=topic, source=source, sha256=sha256, seen_hashes=seen_hashes)

        both_passed = sensitivity["passed"] and similarity["passed"]
        combined_score = int(round((sensitivity["score"] * 0.5) + (similarity["score"] * 0.5)))

        record = {
            "attempt": attempt + 1,
            "source": source,
            "file_path": fetched.get("file_path"),
            "filename": fetched.get("filename"),
            "size_bytes": size_bytes,
            "sha256": sha256,
            "sensitivity": sensitivity,
            "similarity": similarity,
            "combined_score": combined_score,
            "accepted": both_passed,
        }
        attempts.append(record)

        if sensitivity["passed"]:
            if best_candidate is None or combined_score > best_candidate["combined_score"]:
                best_candidate = record

        if both_passed:
            chosen = record
            break

        # Failed sensitivity or similarity -> exclude & retry with a new image
        if source:
            exclude_sources.append(source)
        if sha256:
            seen_hashes.add(sha256)

    final_img = chosen or best_candidate
    status = "approved" if chosen else ("best_fallback" if best_candidate else "rejected")

    audit = {
        "status": status,
        "topic": topic,
        "attempts_made": len(attempts),
        "max_attempts": max_attempts,
        "selected_source": final_img["source"] if final_img else None,
        "selected_file": final_img["file_path"] if final_img else None,
        "sensitivity_score": final_img["sensitivity"]["score"] if final_img else 0,
        "similarity_score": final_img["similarity"]["score"] if final_img else 0,
        "checked_at": utc_now_iso(),
        "attempts": attempts,
    }

    # Step 4: Save approved cover_image & audit report on course session
    meta = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    if final_img and final_img.get("file_path"):
        meta["cover_image"] = final_img["file_path"]
    meta["image_audit"] = audit
    session["metadata"] = meta
    api_put(f"/sessions/{session_id}", {"session": session})

    record_dag_run(
        dag_id="course_image_pipeline",
        dag_run_id=dag_run_id,
        target_type="course_image",
        target_id=session_id,
        state="success",
        result_summary={
            "status": status,
            "topic": topic,
            "attempts_made": len(attempts),
            "selected_source": audit["selected_source"],
            "sensitivity_score": audit["sensitivity_score"],
            "similarity_score": audit["similarity_score"],
        },
        triggered_by=triggered_by,
    )
    return audit


with DAG(
    dag_id="course_image_pipeline",
    description="Fetches a course cover image, checks sensitivity and topic similarity, and retries up to 3 times if rejected.",
    start_date=datetime(2025, 1, 1),
    schedule=None,
    catchup=False,
    tags=["jinvexa", "images", "safety", "similarity"],
) as dag:
    PythonOperator(
        task_id="fetch_verify_and_retry_course_image",
        python_callable=run_course_image_pipeline,
    )
