"""Airflow DAG 3: Quality & safety audit for ALL generated courses (curated & normal AI courses)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from airflow import DAG
from airflow.operators.python import PythonOperator

from jinvexa.common import api_get, api_post, api_put, evaluate_course_quality, record_dag_run


def run_course_quality_check(**context):
    conf = (context.get("dag_run") and context["dag_run"].conf) or {}
    session_id = conf.get("session_id")
    curated_id = conf.get("curated_id")
    triggered_by = conf.get("triggered_by", "airflow")
    dag_run_id = context["dag_run"].run_id if context.get("dag_run") else "manual"

    if not session_id:
        record_dag_run(
            dag_id="course_quality_check",
            dag_run_id=dag_run_id,
            target_type="course_session",
            target_id="missing",
            state="failed",
            result_summary={"error": "session_id not provided in dag_run.conf"},
            triggered_by=triggered_by,
        )
        raise ValueError("session_id is required in dag_run.conf")

    session_resp = api_get(f"/sessions/{session_id}")
    session = session_resp.get("session") or session_resp
    manifest_resp = api_get(f"/files/manifests/{session_id}")
    manifest = (
        manifest_resp.get("manifest")
        if isinstance(manifest_resp, dict) and isinstance(manifest_resp.get("manifest"), dict)
        else (manifest_resp if isinstance(manifest_resp, dict) else {})
    )
    watch_order = manifest.get("watch_order", []) if isinstance(manifest, dict) else []
    main_topic = (
        (manifest or {}).get("main_topic")
        or ((session.get("learning_plan") or {}).get("main_topic"))
        or "Generated Course"
    )

    lessons: List[Dict[str, Any]] = []
    for item in watch_order:
        lesson_file = (
            item.get("text_file")
            or item.get("lesson_file")
            or item.get("file_path")
            or ""
        )
        content = ""
        if lesson_file:
            try:
                lr = api_post("/files/lessons/read", {"lesson_file": lesson_file})
                content = lr.get("content") or lr.get("lesson_text") or lr.get("text") or ""
            except Exception as exc:
                content = ""
                print(f"[Graphs] Could not read lesson {lesson_file}: {exc}")
        lessons.append({"topic": item.get("topic", ""), "content": content})

    report = evaluate_course_quality(main_topic=main_topic, lessons=lessons)

    # 1. Persist quality report directly on the generated course session metadata
    meta = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    meta["quality_check"] = report
    if report["status"] == "rejected":
        meta["safety_rejected"] = True
    session["metadata"] = meta
    api_put(f"/sessions/{session_id}", {"session": session})

    # 2. If linked to a curated course (via conf or session metadata), update curated record too
    linked_curated_id = curated_id or meta.get("curated_id")
    if linked_curated_id:
        curated_patch: Dict[str, Any] = {
            "course_quality_status": report["status"],
            "course_quality_score": report["score"],
            "course_quality_report": report,
        }
        if report["status"] == "rejected":
            curated_patch["status"] = "rejected"
        api_put(f"/curated/{linked_curated_id}", curated_patch)

    record_dag_run(
        dag_id="course_quality_check",
        dag_run_id=dag_run_id,
        target_type="course_session",
        target_id=session_id,
        state="success",
        result_summary={
            "status": report["status"],
            "score": report["score"],
            "total_lessons": report["total_lessons"],
            "safety_findings_count": len(report["safety_findings"]),
            "issues": report["issues"],
            "curated_id": linked_curated_id,
        },
        triggered_by=triggered_by,
    )
    return report


with DAG(
    dag_id="course_quality_check",
    description="Audits generated courses (curated & normal AI courses) for sensitive content, harmful topics, and completeness.",
    start_date=datetime(2025, 1, 1),
    schedule=None,
    catchup=False,
    tags=["jinvexa", "courses", "safety", "quality"],
) as dag:
    PythonOperator(
        task_id="audit_generated_course_quality",
        python_callable=run_course_quality_check,
    )
