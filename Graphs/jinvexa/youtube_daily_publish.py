"""Airflow DAG: Scheduled daily YouTube lesson generation & upload dispatcher."""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator

from jinvexa.common import api_post, record_dag_run, utc_now_iso


def run_youtube_daily_dispatch(**context):
    conf = (context.get("dag_run") and context["dag_run"].conf) or {}
    triggered_by = conf.get("triggered_by", "schedule_15m")
    dag_run_id = context["dag_run"].run_id if context.get("dag_run") else "scheduled"

    res = api_post("/youtube/dispatch-due", {})
    summary = {
        "checked_at": utc_now_iso(),
        **res,
    }
    record_dag_run(
        dag_id="youtube_daily_publish",
        dag_run_id=dag_run_id,
        target_type="youtube_batch",
        target_id=conf.get("series_id", "all_active"),
        state="success",
        result_summary=summary,
        triggered_by=triggered_by,
    )
    return summary


with DAG(
    dag_id="youtube_daily_publish",
    description="Checks active approved YouTube series every 15 minutes and generates/uploads due daily lessons at the admin-configured IST time.",
    start_date=datetime(2025, 1, 1),
    schedule="*/15 * * * *",
    catchup=False,
    tags=["jinvexa", "youtube", "scheduler", "daily"],
) as dag:
    PythonOperator(
        task_id="dispatch_due_youtube_episodes",
        python_callable=run_youtube_daily_dispatch,
    )
