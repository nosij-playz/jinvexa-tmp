"""Airflow DAG 6: Periodic engagement & explainable risk-signal rollup across all organisations."""

from __future__ import annotations

from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator

from jinvexa.common import api_get, api_post, record_dag_run, utc_now_iso


def run_org_risk_and_gap_rollup(**context):
    conf = (context.get("dag_run") and context["dag_run"].conf) or {}
    triggered_by = conf.get("triggered_by", "schedule_6h")
    dag_run_id = context["dag_run"].run_id if context.get("dag_run") else "scheduled"

    summary_resp = api_get("/org/platform/summary")
    orgs = summary_resp.get("organisations", [])
    totals = {"organisations_checked": 0, "total_signals": 0, "by_org": []}

    for org in orgs:
        oid = org["id"]
        sig_resp = api_get(f"/org/{oid}/reports/risk-signals")
        signals = sig_resp.get("risk_signals", [])
        ov = api_get(f"/org/{oid}/reports/overview")
        totals["organisations_checked"] += 1
        totals["total_signals"] += len(signals)
        totals["by_org"].append({
            "org_id": oid,
            "learners": ov.get("learners", 0),
            "total_events": ov.get("total_events", 0),
            "risk_signals_count": len(signals),
        })
        if signals:
            try:
                api_post("/org/audit-logs", {
                    "org_id": oid,
                    "actor_id": "airflow",
                    "actor_role": "system",
                    "actor_name": "Risk Monitor",
                    "action": "risk_signals_rollup",
                    "resource_type": "org_report",
                    "resource_id": oid,
                    "details": {"risk_signals_count": len(signals)},
                    "source": "airflow",
                })
            except Exception as exc:
                print(f"[Graphs] audit log failed for {oid}: {exc}")

    totals["checked_at"] = utc_now_iso()
    record_dag_run(
        dag_id="org_risk_and_gap_rollup",
        dag_run_id=dag_run_id,
        target_type="org_risk",
        target_id="all_organisations",
        state="success",
        result_summary=totals,
        triggered_by=triggered_by,
    )
    return totals


with DAG(
    dag_id="org_risk_and_gap_rollup",
    description="Scans org learning events every 6h to produce explainable risk signals and engagement rollups.",
    start_date=datetime(2025, 1, 1),
    schedule="0 */6 * * *",
    catchup=False,
    tags=["jinvexa", "organisation", "analytics", "risk"],
) as dag:
    PythonOperator(
        task_id="rollup_org_risk_signals",
        python_callable=run_org_risk_and_gap_rollup,
    )
