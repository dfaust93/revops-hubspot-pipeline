"""
Airflow DAG — Daily HubSpot pipeline ETL to DuckDB.

Tasks + order are generated from run_pipeline.build_stages() so this DAG and the
CLI (`python run_pipeline.py`) can never drift. Full 17-stage order:

  start → dim_stage → dim_pipeline → owners → deals → activities → companies →
  contacts → associations → geography → activity_attribution → stage_history →
  normalize → quality → pipeline → velocity → progression → lifecycle → end

Sequential chain — DuckDB is single-writer, all tasks run one at a time.
"""

import sys
from pathlib import Path
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.operators.bash import BashOperator

HUBSPOT_DIR = Path(__file__).resolve().parent.parent

default_args = {
    "owner": "data_team",
    "depends_on_past": False,
    "start_date": datetime(2026, 3, 17),
    "email_on_failure": False,
    "email_on_retry": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}


def _run_stage(stage_name: str, **ctx):
    """Run one pipeline stage via the shared run_pipeline stage registry."""
    if HUBSPOT_DIR not in sys.path:
        sys.path.insert(0, HUBSPOT_DIR)
    from run_pipeline import build_stages

    build_stages(full_refresh=False)[stage_name]()


# Stage names + order come from the single source of truth. Import is done with a
# path shim so the DAG file parses in the Airflow scheduler environment.
if HUBSPOT_DIR not in sys.path:
    sys.path.insert(0, HUBSPOT_DIR)
from run_pipeline import build_stages  # noqa: E402

STAGE_NAMES = list(build_stages().keys())


with DAG(
    "hubspot_deals_daily",
    default_args=default_args,
    description="Daily HubSpot ETL → DuckDB (stages from run_pipeline.build_stages)",
    schedule_interval="0 6 * * *",
    catchup=False,
    tags=["hubspot", "deals", "duckdb", "daily"],
) as dag:
    start_task = BashOperator(
        task_id="start",
        bash_command='echo "Starting HubSpot ETL at $(date)"',
    )
    end_task = BashOperator(
        task_id="end",
        bash_command='echo "HubSpot ETL completed at $(date)"',
    )

    prev = start_task
    for name in STAGE_NAMES:
        task = PythonOperator(
            task_id=name,
            python_callable=_run_stage,
            op_kwargs={"stage_name": name},
        )
        prev >> task
        prev = task
    prev >> end_task
