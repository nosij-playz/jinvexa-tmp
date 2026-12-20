"""Airflow DAG 5: Daily 12:00 AM lifecycle expiry for org tokens, invitations, assignments & onboarding."""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator

from jinvexa.common import api_post, record_dag_run


def run_org_lifecycle_expiry(**context):
    conf = (context.get("dag_run") and context["dag_run"].conf) or {}
    triggered_by = conf.get("triggered_by", "schedule_midnight")
    dag_run_id = context["dag_run"].run_id if context.get("dag_run") else "scheduled"

    res = api_post("/org/lifecycle/expire", {})
    record_dag_run(
        dag_id="org_expiry_and_lifecycle",
        dag_run_id=dag_run_id,
        target_type="org_lifecycle",
        target_id="all_organisations",
        state="success",
        result_summary=res,
        triggered_by=triggered_by,
    )
    return res


with DAG(
    dag_id="org_expiry_and_lifecycle",
    description="Daily 12:00 AM expiry check for org access tokens, invitations, course assignments, and onboarding links.",
    start_date=datetime(2025, 1, 1),
    schedule="0 0 * * *",
    catchup=False,
    tags=["jinvexa", "organisation", "expiry", "daily"],
) as dag:
    PythonOperator(
        task_id="expire_overdue_org_entities",
        python_callable=run_org_lifecycle_expiry,
    )
