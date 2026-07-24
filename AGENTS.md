# AGENTS.md

## Quick start
- Local runs require `HUBSPOT_ACCESS_TOKEN` (format in `.env.example`).
- DuckDB-only; no `DATABASE_URL`/Supabase setup.
- CI uses Python 3.11 and installs deps with `pip install duckdb requests pandas plotly`.

## Pipeline entrypoints
- Orchestrated runner: `python run_pipeline.py` with `--full`, `--skip-history`, or `--only <stage>`.
- Stage order is `dim_stage -> dim_pipeline -> owners -> deals -> activities -> companies -> contacts -> associations -> geography -> stage_history -> normalize -> quality -> pipeline -> velocity -> progression -> lifecycle`.
- Validation: `python validate_data.py` (fast) or `python validate_data.py --full` (deep).
- ETL modules live in `etl/`, analytics in `analytics/`; the dashboard is the Streamlit app (`streamlit_app.py` + `dashboard_app/` + `pages/`), run with `streamlit run streamlit_app.py`.

## Data outputs
- Main DuckDB output is `hubspot_deals.duckdb`; CI uploads it as an artifact.
- Scheduled workflow runs the Airflow DAG in `dags/daily.py` (calls `run_pipeline.py`'s stages).
