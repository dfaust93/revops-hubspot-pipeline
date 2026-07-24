"""RevOps dashboard — Overview.

Run: streamlit run streamlit_app.py
Every metric is read from the reporting (rpt_*) tables — nothing is computed in
Python here. Headline KPIs come from rpt_deals_monthly, the stage funnel from
rpt_funnel_monthly; both are date-grained on the deal create month, so the
sidebar create-date filter applies (month-granular). Other pages live in pages/.
"""

import streamlit as st

from dashboard_app import charts, data, metrics
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import show_table  # noqa: F401  (kept for parity with pages)

st.set_page_config(page_title="RevOps Dashboard", page_icon="📊", layout="wide")

st.title("📊 RevOps Dashboard — Overview")
st.caption(f"Data as of {data.freshness('rpt_deals_monthly')} · cached up to 5 min")
f = sidebar_filters()

m = f.apply_monthly(data.table("rpt_deals_monthly"))
if m.empty:
    st.warning("No deals match the current filters.")
    st.stop()

k = metrics.kpis(m)

# cold + metric-grade come from flag tables, scoped to the in-filter deal ids.
# deals_base() is a plain projection (no metric math) used only to resolve which
# deals fall inside the create-date/pipeline/owner selection.
ids = set(f.filter_deals(data.deals_base())["id"])
act = data.table("rpt_deal_last_activity")
if not act.empty:
    # data.table() already returns the latest snapshot only; just scope to the
    # in-filter deal ids.
    act = act[act["deal_id"].isin(ids)]
    cold = int((act["engagement_health"] == "GOING COLD").sum())
else:
    cold = 0
flags = data.table("dq_deal_flags")
flags = flags[flags["deal_id"].isin(ids)] if not flags.empty else flags
mg_total = len(flags)
mg_grade = int(flags["is_metric_grade"].fillna(False).astype(bool).sum()) if mg_total else 0
mg_pct = (100 * mg_grade / mg_total) if mg_total else 0

charts.kpi_row([
    ("Pipeline value", charts.money(k["pipeline_value"]), None),
    ("Weighted forecast", charts.money(k["weighted_forecast"]), None),
    ("Win rate (closed)", f"{k['win_rate']:.1f}%", None),
    ("Avg days to close", f"{k['avg_days_to_close']:.0f}d", None),
])
# stalled = not-won/not-lost (forecast basis) minus strictly-open (cls_open).
# Surfaced so the Open (226) vs Going-cold (over open+stalled) bases reconcile.
stalled = int(m["forecast_basis_deals"].sum() - m["open_deals"].sum())
charts.kpi_row([
    ("Open deals", f"{k['open_deals']:,}", None),
    ("Stalled deals", f"{stalled:,}", None),
    ("Won value", charts.money(k["won_value"]), None),
    ("Deals going cold", f"{cold:,}", None),
    ("Metric-grade deals", f"{mg_grade}/{mg_total}", f"{mg_pct:.0f}%"),
])

st.divider()
left, right = st.columns(2)

with left:
    fm = f.apply_monthly(data.table("rpt_funnel_monthly"))
    open_stage = fm[fm["is_open"]] if not fm.empty else fm
    if open_stage.empty:
        st.info("No open deals for the current filters.")
    else:
        by_stage = (
            open_stage.groupby(["stage_name", "canonical_order"], dropna=False, as_index=False)
            ["deal_count"].sum()
            .rename(columns={"stage_name": "stage_label", "deal_count": "deal_count"})
            .sort_values("canonical_order")
        )
        charts.funnel_chart(by_stage, "stage_label", "deal_count", "Open deals by stage")

with right:
    trend = (
        m.groupby("month", as_index=False)
        .agg(created=("deals_created", "sum"), won=("won_deals", "sum"))
        .sort_values("month")
    )
    trend = trend.melt("month", var_name="metric", value_name="deals")
    charts.line(trend, "month", "deals",
                "Deals created vs won by create cohort (recent months incomplete)",
                color="metric",
                labels={"month": "Created month", "deals": "Deals", "metric": ""})

st.divider()
st.subheader("7-day movers")
delta = f.apply(data.table("rpt_pipeline_delta"))  # pipeline filter only (no owner col)
moved = delta[delta["amount_delta_7d"] != 0] if not delta.empty else delta
if moved.empty:
    st.info("No 7-day movement yet — needs 7+ daily snapshots.")
else:
    cols = ["pipeline", "stage_name", "deal_count_delta_7d", "amount_delta_7d", "amount_delta_pct"]
    gain, loss = st.columns(2)
    with gain:
        st.markdown("**Top gainers (Δ value, 7d)**")
        show_table(moved.sort_values("amount_delta_7d", ascending=False)[cols].head(8),
                   money=["amount_delta_7d"], pct=["amount_delta_pct"])
    with loss:
        st.markdown("**Top decliners (Δ value, 7d)**")
        show_table(moved.sort_values("amount_delta_7d")[cols].head(8),
                   money=["amount_delta_7d"], pct=["amount_delta_pct"])

st.caption(
    "All metrics read from the rpt_* reporting tables (rpt_deals_monthly, "
    "rpt_funnel_monthly); win rate = won/closed pooled, forecast = rpt weighted "
    "(hs_forecast or amount×prob, 0.5 default). Date filter = HubSpot create month. "
    "Source: hubspot_deals.duckdb (read-only)."
)
