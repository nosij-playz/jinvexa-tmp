"""Airflow DAG 2: Daily 12:00 AM expiry check for curated documents & their generated courses."""

from __future__ import annotations

from datetime import date, datetime

from airflow import DAG
from airflow.operators.python import PythonOperator

from jinvexa.common import api_get, api_post, record_dag_run, utc_now_iso


def run_course_expiry_check(**context):
    conf = (context.get("dag_run") and context["dag_run"].conf) or {}
    triggered_by = conf.get("triggered_by", "schedule_midnight")
    dag_run_id = context["dag_run"].run_id if context.get("dag_run") else "scheduled"

    today_str = date.today().isoformat()
    res = api_post("/curated/expire-check", {"as_of_date": today_str})
    summary = {
        "as_of_date": today_str,
        "checked_at": utc_now_iso(),
        **res,
    }
    record_dag_run(
        dag_id="course_expiry_check",
        dag_run_id=dag_run_id,
        target_type="batch",
        target_id=today_str,
        state="success",
        result_summary=summary,
        triggered_by=triggered_by,
    )
    return summary


with DAG(
    dag_id="course_expiry_check",
    description="Runs daily at 12:00 AM to reject expired curated docs and mark their generated courses as Course Expired.",
    start_date=datetime(2025, 1, 1),
    schedule="0 0 * * *",
    catchup=False,
    tags=["jinvexa", "curated", "expiry", "daily"],
) as dag:
    PythonOperator(
        task_id="check_and_expire_curated_courses",
        python_callable=run_course_expiry_check,
    )
