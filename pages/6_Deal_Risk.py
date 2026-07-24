"""Deal Risk — surfaces rpt_deal_velocity (priority scoring + intervention).

Per-deal velocity/risk snapshot built by analytics/velocity.py. Filtered to the
latest snapshot_date, then pipeline/owner via the sidebar (no create-date grain —
this is a current-state risk view, not a cohort). Sorted by priority_score so the
deals needing intervention surface first. No metric math in Python.
"""

import streamlit as st

from dashboard_app import charts, data
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import show_table

st.set_page_config(page_title="Deal Risk", page_icon="🚨", layout="wide")
st.title("🚨 Deal Risk")
st.caption(f"Data as of {data.freshness('rpt_deal_velocity', 'snapshot_date')}")
f = sidebar_filters()

dv = data.table("rpt_deal_velocity")
if not dv.empty:
    dv = f.apply(dv)  # pipeline + owner
if dv.empty:
    st.warning("No open deals match the current filters.")
    st.stop()

at_risk = dv["velocity_category"].isin(["STALLED", "REGRESSED"])
charts.kpi_row([
    ("Stalled", f"{int((dv['velocity_category'] == 'STALLED').sum()):,}", None),
    ("Regressed", f"{int((dv['velocity_category'] == 'REGRESSED').sum()):,}", None),
    ("Zombies", f"{int(dv['is_zombie'].fillna(False).astype(bool).sum()):,}", None),
    ("Whales at risk",
     f"{int((dv['is_whale'].fillna(False).astype(bool) & at_risk).sum()):,}", None),
])

st.divider()
left, right = st.columns([1, 2])

with left:
    order = ["ACCELERATING", "ON_TRACK", "SLOWING", "STALLED", "REGRESSED"]
    by_cat = dv.groupby("velocity_category", as_index=False)["deal_id"].count()
    by_cat = by_cat.rename(columns={"deal_id": "deals"})
    by_cat["velocity_category"] = by_cat["velocity_category"].astype("category")
    by_cat["velocity_category"] = by_cat["velocity_category"].cat.set_categories(order)
    by_cat = by_cat.sort_values("velocity_category")
    charts.bar(by_cat, "velocity_category", "deals", "Deals by velocity category",
               labels={"velocity_category": "Category", "deals": "Deals"})

with right:
    st.markdown("**Action queue — highest priority first**")
    dv = dv.assign(deal_owner=data.owner_names(dv["deal_owner"]))
    show_table(
        dv.sort_values("priority_score", ascending=False)[
            ["dealname", "pipeline", "deal_owner", "velocity_category",
             "intervention_reason", "days_since_last_activity", "amount"]
        ].head(100),
        money=["amount"],
    )

st.caption(
    "priority_score, velocity_category and intervention_reason come from "
    "rpt_deal_velocity (analytics/velocity.py): actual vs benchmark dwell, "
    "backward transitions, engagement health and whale/zombie flags. "
    "Source: hubspot_deals.duckdb (read-only)."
)
