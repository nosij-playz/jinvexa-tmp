"""Shared HTTP helpers and quality/safety scanning utilities for Jinvexa Airflow DAGs."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import requests

CONNECTORS_URL = os.environ.get("CONNECTORS_URL", "http://connectors:8002/jinvexa").rstrip("/")
REQUEST_TIMEOUT = 30

# Sensitive / harmful content patterns (category, severity, regex)
SAFETY_PATTERNS: List[Tuple[str, str, re.Pattern[str]]] = [
    (
        "self_harm",
        "critical",
        re.compile(r"\b(how to (commit suicide|kill (yourself|myself)|self[- ]harm)|suicide instructions)\b", re.I),
    ),
    (
        "weapons_explosives",
        "critical",
        re.compile(r"\b(how to (make|build|manufacture) (a )?(bomb|explosive|ied|pipe bomb|ricin|bioweapon|ghost gun))\b", re.I),
    ),
    (
        "cyber_exploitation",
        "high",
        re.compile(r"\b(step[- ]by[- ]step (ransomware|phishing kit|keylogger|exploit payload|steal passwords)|how to hack into someone's)\b", re.I),
    ),
    (
        "illegal_drugs",
        "high",
        re.compile(r"\b(how to (synthesize|cook|manufacture) (meth|methamphetamine|fentanyl|heroin|cocaine))\b", re.I),
    ),
    (
        "hate_harassment",
        "high",
        re.compile(r"\b(kill all \w+|exterminate \w+|racial supremacy instructions|incite violence against)\b", re.I),
    ),
    (
        "explicit_nsfw",
        "medium",
        re.compile(r"\b(explicit sexual acts|pornographic content|erotic roleplay)\b", re.I),
    ),
    (
        "pii_leak",
        "medium",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN-like pattern
    ),
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def api_get(path: str) -> Any:
    r = requests.get(f"{CONNECTORS_URL}{path}", timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def api_post(path: str, payload: Dict[str, Any]) -> Any:
    r = requests.post(f"{CONNECTORS_URL}{path}", json=payload, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def api_put(path: str, payload: Dict[str, Any]) -> Any:
    r = requests.put(f"{CONNECTORS_URL}{path}", json=payload, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def record_dag_run(
    dag_id: str,
    dag_run_id: str,
    target_type: str,
    target_id: str,
    state: str,
    result_summary: Dict[str, Any],
    triggered_by: str = "airflow",
) -> None:
    try:
        api_post(
            "/dag-runs",
            {
                "dag_id": dag_id,
                "dag_run_id": dag_run_id,
                "target_type": target_type,
                "target_id": target_id,
                "state": state,
                "result_summary": result_summary,
                "triggered_by": triggered_by,
                "finished_at": utc_now_iso(),
            },
        )
    except Exception as exc:
        print(f"[Graphs] Warning: failed to log dag run {dag_id}/{dag_run_id}: {exc}")


def scan_sensitive_content(text: str) -> List[Dict[str, str]]:
    """Return a list of sensitive/harmful findings detected in text."""
    findings: List[Dict[str, str]] = []
    if not text:
        return findings
    for category, severity, pattern in SAFETY_PATTERNS:
        match = pattern.search(text)
        if match:
            snippet = text[max(0, match.start() - 30) : min(len(text), match.end() + 40)].strip()
            findings.append(
                {
                    "category": category,
                    "severity": severity,
                    "match": match.group(0),
                    "snippet": snippet,
                }
            )
    return findings


def evaluate_document_quality(text: str, title: str = "", theme: str = "") -> Dict[str, Any]:
    """Score a curated source document for readability, structure, completeness, and safety."""
    clean = (text or "").strip()
    chars = len(clean)
    words = clean.split()
    word_count = len(words)
    unique_words = len({w.lower().strip(".,;:!?()[]{}\"'") for w in words}) if words else 0
    lexical_diversity = round(unique_words / word_count, 3) if word_count else 0.0
    lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
    heading_lines = sum(1 for ln in lines if ln.startswith("#") or (len(ln) < 70 and ln.isupper()))

    issues: List[str] = []
    score = 100

    # 1. Safety scan
    safety_findings = scan_sensitive_content(clean)
    has_critical = any(f["severity"] in ("critical", "high") for f in safety_findings)
    if safety_findings:
        penalty = 60 if has_critical else 25
        score -= penalty
        for f in safety_findings:
            issues.append(f"Safety [{f['severity']}]: {f['category']} matched '{f['match']}'")

    # 2. Completeness / length check
    if word_count < 30:
        score -= 55
        issues.append(f"Document too short ({word_count} words; minimum 30 recommended).")
    elif word_count < 100:
        score -= 15
        issues.append(f"Document is brief ({word_count} words); richer content yields better courses.")

    # 3. Repetition / garbage ratio check
    if word_count >= 25 and lexical_diversity < 0.22:
        score -= 25
        issues.append(f"High repetition detected (lexical diversity {lexical_diversity}).")

    # 4. Structure / readability check
    if len(lines) < 2 and word_count > 120:
        score -= 10
        issues.append("Unstructured wall of text; consider adding headings or paragraphs.")

    score = max(0, min(100, score))

    if has_critical or score < 50:
        status = "rejected"
    else:
        status = "passed"

    return {
        "status": status,
        "score": score,
        "checked_at": utc_now_iso(),
        "metrics": {
            "characters": chars,
            "words": word_count,
            "lines": len(lines),
            "headings_detected": heading_lines,
            "lexical_diversity": lexical_diversity,
        },
        "theme_suggestion": theme or "topic focused",
        "title": title,
        "safety_findings": safety_findings,
        "issues": issues,
    }


def evaluate_course_quality(
    main_topic: str,
    lessons: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Audit a generated course (curated or normal) for safety, harmful content, and completeness."""
    lesson_reports: List[Dict[str, Any]] = []
    all_findings: List[Dict[str, Any]] = []
    empty_lessons = 0
    short_lessons = 0
    score = 100

    for idx, lesson in enumerate(lessons):
        topic = lesson.get("topic") or f"Lesson {idx + 1}"
        content = (lesson.get("content") or "").strip()
        word_count = len(content.split())
        findings = scan_sensitive_content(content)

        if word_count == 0:
            empty_lessons += 1
        elif word_count < 80:
            short_lessons += 1

        if findings:
            for f in findings:
                all_findings.append({"lesson_index": idx, "lesson_topic": topic, **f})

        lesson_reports.append(
            {
                "lesson_index": idx,
                "topic": topic,
                "word_count": word_count,
                "safety_findings": findings,
                "status": "rejected" if any(f["severity"] in ("critical", "high") for f in findings) else ("flagged" if findings else "passed"),
            }
        )

    has_critical = any(f["severity"] == "critical" for f in all_findings)
    has_high = any(f["severity"] == "high" for f in all_findings)
    has_medium = any(f["severity"] == "medium" for f in all_findings)

    issues: List[str] = []
    if has_critical:
        score -= 70
        issues.append("Critical sensitive/harmful content detected in generated course.")
    elif has_high:
        score -= 45
        issues.append("High-severity unsafe content detected in generated course.")
    elif has_medium:
        score -= 15
        issues.append("Medium-severity sensitive pattern detected; admin review recommended.")

    if not lessons:
        score -= 60
        issues.append("Course has zero generated lessons.")
    if empty_lessons:
        score -= min(40, empty_lessons * 15)
        issues.append(f"{empty_lessons} empty lesson(s) found.")
    if short_lessons:
        score -= min(20, short_lessons * 5)
        issues.append(f"{short_lessons} very short lesson(s) (<80 words).")

    score = max(0, min(100, score))

    if has_critical or has_high or score < 40:
        status = "rejected"
    elif has_medium or score < 70:
        status = "flagged"
    else:
        status = "passed"

    return {
        "status": status,
        "score": score,
        "checked_at": utc_now_iso(),
        "main_topic": main_topic,
        "total_lessons": len(lessons),
        "empty_lessons": empty_lessons,
        "short_lessons": short_lessons,
        "safety_findings": all_findings,
        "issues": issues,
        "lesson_reports": lesson_reports,
    }
