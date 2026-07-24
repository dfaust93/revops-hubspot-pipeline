"""Forecast — raw vs probability-weighted, monthly won trend. All read from rpt_*.

KPIs come from rpt_deals_monthly (raw_forecast / weighted_forecast mirror
rpt_forecast_summary's raw_pipeline_value / probability_weighted_value). The
per-deal drill-down comes from rpt_forecast_detail. No forecast math in Python.
"""

import streamlit as st

from dashboard_app import charts, data
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import pretty, show_table

st.set_page_config(page_title="Forecast", page_icon="🔮", layout="wide")
st.title("🔮 Forecast")
st.caption(f"Data as of {data.freshness('rpt_deals_monthly')}")
f = sidebar_filters()

m = f.apply_monthly(data.table("rpt_deals_monthly"))
if m.empty:
    st.warning("No deals match the current filters.")
    st.stop()

raw = float(m["raw_forecast"].sum())
weighted = float(m["weighted_forecast"].sum())
won_value = float(m["won_value"].sum())
# Count of the forecast population (not won/not lost) so the deal count matches
# the raw/weighted dollar figures above. Not open_deals (cls_open), which excludes
# stalled/unclassified non-terminal deals and would not divide into raw/weighted.
forecast_deals = int(m["forecast_basis_deals"].sum())

charts.kpi_row([
    ("Open pipeline (raw)", charts.money(raw), None),
    ("Weighted forecast", charts.money(weighted), None),
    ("Won value", charts.money(won_value), None),
    ("Deals in forecast", f"{forecast_deals:,}", None),
])

by_pipe = m.groupby("pipeline", as_index=False).agg(
    raw_pipeline_value=("raw_forecast", "sum"),
    probability_weighted_value=("weighted_forecast", "sum"),
)
melted = by_pipe.melt("pipeline", var_name="basis", value_name="value")
melted["basis"] = melted["basis"].map(
    {"raw_pipeline_value": "Raw pipeline", "probability_weighted_value": "Weighted forecast"}
)
melted["pipeline"] = melted["pipeline"].map(pretty)
charts.bar(melted, "pipeline", "value", "Forecast basis by pipeline", color="basis",
           barmode="group", labels={"pipeline": "Pipeline", "value": "Value", "basis": ""})

st.subheader("Won value by create cohort")
trend = m.groupby("month", as_index=False)["won_value"].sum().sort_values("month")
if not trend.empty:
    charts.line(trend, "month", "won_value",
                "Won value by create cohort (recent months incomplete)",
                labels={"month": "Created month", "won_value": "Won value"})
    st.caption(
        "Axis is the deal **create** month, not close month. Recent months trend "
        "down because those deals have not had time to close (right-censored) — "
        "this is maturation, not a real decline."
    )

st.subheader("Open deals (weighted)")
fd = data.table("rpt_forecast_detail")
if not fd.empty:
    fd = f.apply(fd)  # pipeline (rpt_forecast_detail carries no usable owner)
    fd = fd.assign(deal_owner=data.owner_names(fd["deal_owner"]))
    show_table(
        fd.sort_values("weighted_amount", ascending=False)[
            ["dealname", "pipeline", "current_stage_name", "deal_owner",
             "amount", "probability", "weighted_amount"]
        ].head(100),
        money=["amount", "weighted_amount"], pct=["probability"],
    )
