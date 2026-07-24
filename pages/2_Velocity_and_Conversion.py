"""Velocity & Conversion — stage dwell, stage-to-stage conversion, benchmarks.

These are pre-aggregated over full deal history and carry no per-deal create date,
so the create-date filter does not apply here (pipeline filter does).
"""

import streamlit as st

from dashboard_app import charts, data
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import show_table

st.set_page_config(page_title="Velocity & Conversion", page_icon="⚡", layout="wide")
st.title("⚡ Velocity & Conversion")
f = sidebar_filters()
st.caption(
    f"Data as of {data.freshness('rpt_pipeline_velocity')} · "
    "all-time metrics — the create-date filter does not apply on this page."
)

# Avg days to close is pooled from rpt_deals_monthly (Σdays / Σdeals) so it matches
# the Overview definition, instead of averaging per-pipeline averages (avg-of-rates).
# Date filter intentionally does not apply on this page, so use apply() (pipeline/owner).
vel = f.apply(data.table("rpt_pipeline_velocity"))
dm = f.apply(data.table("rpt_deals_monthly"))
if not dm.empty:
    days_n = int(dm["close_deals_n"].sum())
    avg_days = (dm["close_days_sum"].sum() / days_n) if days_n else 0.0
    charts.kpi_row([
        ("Avg days to close", f"{avg_days:.0f}d", None),
        ("Won deals measured", f"{days_n:,}", None),
        ("Pipelines measured", f"{len(vel)}", None),
    ])

st.subheader("Time in stage (all deals)")
st.caption("Median dwell across ALL deals regardless of outcome.")
dwell = f.apply(data.table("rpt_stage_dwell_time"))
if dwell.empty:
    st.info("No dwell-time data for the current filters.")
else:
    d = dwell.sort_values("stage_order")
    charts.bar(d, "stage_name", "median_days_in_stage", "Median days in stage",
               color="pipeline", labels={"stage_name": "Stage",
               "median_days_in_stage": "Median days", "pipeline": "Pipeline"})
    show_table(d[["pipeline", "stage_name", "sample_size", "median_days_in_stage",
                  "p90_days_in_stage"]])

st.subheader("Stage-to-stage conversion")
conv = f.apply(data.table("rpt_stage_conversion_rates"))
conv = conv[conv["direction"].str.upper() == "FORWARD"] if "direction" in conv.columns else conv
if conv.empty:
    st.info("No conversion data for the current filters.")
else:
    charts.heatmap(conv, "to_stage_name", "from_stage_name", "transition_pct",
                   "Forward transition % (from → to)")

st.subheader("Velocity benchmarks (won-deal pace)")
st.caption("Stage-residency benchmarks computed from WON deals only — the golden-path pace, not the all-deals median above.")
show_table(f.apply(data.table("mv_stage_velocity_benchmarks")))
