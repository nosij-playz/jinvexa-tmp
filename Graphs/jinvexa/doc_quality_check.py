"""Airflow DAG 1: Check quality & safety of uploaded curated course documents."""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator

from jinvexa.common import api_get, api_put, evaluate_document_quality, record_dag_run


def run_doc_quality_check(**context):
    conf = (context.get("dag_run") and context["dag_run"].conf) or {}
    curated_id = conf.get("curated_id")
    triggered_by = conf.get("triggered_by", "airflow")
    dag_run_id = context["dag_run"].run_id if context.get("dag_run") else "manual"

    if not curated_id:
        # Batch mode: inspect all pending_review documents
        data = api_get("/curated")
        targets = [c for c in data.get("curated_courses", []) if c.get("doc_quality_status") == "pending"]
    else:
        targets = [api_get(f"/curated/{curated_id}")]

    summary = {"checked": 0, "passed": 0, "rejected": 0, "results": []}
    for doc in targets:
        cid = doc["id"]
        text = doc.get("document_content") or ""
        report = evaluate_document_quality(
            text=text,
            title=doc.get("title", ""),
            theme=doc.get("theme_suggestion", ""),
        )
        new_status = "approved" if report["status"] == "passed" else "rejected"
        # Preserve expired/active status if already expired
        if doc.get("is_expired"):
            new_status = "rejected"

        api_put(
            f"/curated/{cid}",
            {
                "doc_quality_status": report["status"],
                "doc_quality_score": report["score"],
                "doc_quality_report": report,
                "status": new_status if doc.get("status") not in ("active", "generating") else doc.get("status"),
            },
        )
        summary["checked"] += 1
        summary["passed" if report["status"] == "passed" else "rejected"] += 1
        summary["results"].append({"curated_id": cid, "status": report["status"], "score": report["score"]})

        record_dag_run(
            dag_id="doc_quality_check",
            dag_run_id=dag_run_id,
            target_type="curated_doc",
            target_id=cid,
            state="success",
            result_summary=report,
            triggered_by=triggered_by,
        )

    if not targets:
        record_dag_run(
            dag_id="doc_quality_check",
            dag_run_id=dag_run_id,
            target_type="batch",
            target_id="pending",
            state="success",
            result_summary=summary,
            triggered_by=triggered_by,
        )
    return summary


with DAG(
    dag_id="doc_quality_check",
    description="Checks uploaded curated documents for completeness, structure, and sensitive/harmful content.",
    start_date=datetime(2025, 1, 1),
    schedule=None,
    catchup=False,
    tags=["jinvexa", "curated", "quality"],
) as dag:
    PythonOperator(
        task_id="evaluate_curated_document_quality",
        python_callable=run_doc_quality_check,
    )
