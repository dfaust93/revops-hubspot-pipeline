"""Pipeline & Funnel — stage distribution (live), aging, per-pipeline health."""

import streamlit as st

from dashboard_app import charts, data
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import show_table

st.set_page_config(page_title="Pipeline & Funnel", page_icon="🫧", layout="wide")
st.title("🫧 Pipeline & Funnel")
st.caption(f"Data as of {data.freshness('rpt_funnel_monthly')}")
f = sidebar_filters()

fm = f.apply_monthly(data.table("rpt_funnel_monthly"))
open_stage = fm[fm["is_open"]] if not fm.empty else fm
if open_stage.empty:
    st.warning("No open deals match the current filters.")
    st.stop()

by_stage = (
    open_stage.groupby(["stage_name", "canonical_order"], dropna=False, as_index=False)
    .agg(deal_count=("deal_count", "sum"), total_amount=("total_amount", "sum"))
    .rename(columns={"stage_name": "stage_label"})
    .sort_values("canonical_order")
)
left, right = st.columns(2)
with left:
    charts.funnel_chart(by_stage, "stage_label", "deal_count", "Open deals by stage")
with right:
    charts.bar(by_stage, "stage_label", "total_amount", "Open value by stage",
               labels={"stage_label": "Stage", "total_amount": "Value"})

st.subheader("Deal aging")
st.caption(f"Open-deal stage aging as of {data.freshness('rpt_deal_stage_aging', 'snapshot_date')} (latest snapshot)")
# deals_base() is a plain projection (no metric math); used only to scope the
# aging flag table to the in-filter deal ids.
deal_ids = set(f.filter_deals(data.deals_base())["id"])
aging = data.table("rpt_deal_stage_aging")  # latest snapshot only (data.table default)
aging = aging[aging["deal_id"].isin(deal_ids)] if not aging.empty else aging
if not aging.empty:
    c1, c2, c3 = st.columns(3)
    c1.metric("Stale deals", int(aging["is_stale"].fillna(False).astype(bool).sum()))
    c2.metric("Slipped deals", int(aging["is_slipped"].fillna(False).astype(bool).sum()))
    c3.metric("Deals tracked", f"{len(aging):,}")
    buckets = aging.groupby("aging_bucket", as_index=False)["deal_id"].count().rename(
        columns={"deal_id": "deal_count"}
    )
    charts.bar(buckets, "aging_bucket", "deal_count", "Deals by aging bucket",
               labels={"aging_bucket": "Aging bucket", "deal_count": "Deals"})
    show_table(
        aging.sort_values("days_in_current_stage", ascending=False)[
            ["dealname", "pipeline", "dealstage_name", "deal_owner", "amount",
             "days_in_current_stage", "aging_bucket"]
        ].head(50),
        money=["amount"],
    )

st.subheader("Pipeline health (all-time)")
show_table(
    f.apply(data.table("rpt_pipeline_health")),
    money=["pipeline_value", "won_value", "lost_value", "avg_deal_size"],
    pct=["win_rate_pct"],
)
