"""Rep Leaderboard — owner performance + source attribution. All read from rpt_*.

Per-owner stats are summed from rpt_deals_monthly. Win rate mirrors
rpt_owner_performance: won / total_deals (NOT won/closed — different denominator
from the Overview page, by design). No metric math in Python.
"""

import streamlit as st

from dashboard_app import charts, data
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import show_table

st.set_page_config(page_title="Rep Leaderboard", page_icon="🏆", layout="wide")
st.title("🏆 Rep Leaderboard")
st.caption(f"Data as of {data.freshness('rpt_deals_monthly')}")
f = sidebar_filters()

m = f.apply_monthly(data.table("rpt_deals_monthly"))
m = m[m["deal_owner"].notna()] if not m.empty else m
if m.empty:
    st.warning("No owned deals match the current filters.")
    st.stop()

# aggregate by owner_id (the grain of the rpt_owner_performance definition), then
# attach the display name — grouping by name would collapse two distinct ids that
# share a display name and double-count that rep.
by_owner = m.groupby("deal_owner", as_index=False).agg(
    total_deals=("deals_created", "sum"),
    deals_won=("won_deals", "sum"),
    deals_lost=("lost_deals", "sum"),
    total_pipeline_value=("total_amount", "sum"),
    won_value=("won_value", "sum"),
)
by_owner["owner_name"] = data.owner_names(by_owner["deal_owner"])
# owner win rate = won / total_deals (rpt_owner_performance definition)
by_owner["win_rate"] = (
    100 * by_owner["deals_won"] / by_owner["total_deals"].replace(0, 1)
).round(1)
team_median = float(by_owner["win_rate"].median())
by_owner["vs_team_median"] = (by_owner["win_rate"] - team_median).round(1)

left, right = st.columns(2)
with left:
    charts.bar(by_owner.sort_values("won_value", ascending=False).head(15),
               "owner_name", "won_value", "Won value by rep",
               labels={"owner_name": "Owner", "won_value": "Won value"})
with right:
    charts.bar(by_owner.sort_values("win_rate", ascending=False).head(15),
               "owner_name", "win_rate", "Win rate % by rep (of all deals)",
               hline=team_median, hline_label=f"Team median {team_median:.1f}%",
               labels={"owner_name": "Owner", "win_rate": "Win rate %"})

show_table(
    by_owner.drop(columns=["deal_owner"]).sort_values("won_value", ascending=False),
    money=["total_pipeline_value", "won_value"], pct=["win_rate", "vs_team_median"],
)

st.subheader("Attribution (all-time)")
src = f.apply(data.table("rpt_source_attribution"))
if not src.empty:
    by_chan = src.groupby("channel", as_index=False).agg(
        total_deals=("total_deals", "sum"),
        won_deals=("won_deals", "sum"),
        won_value=("won_value", "sum"),
    )
    by_src = src.groupby("source_channel", as_index=False).agg(
        total_deals=("total_deals", "sum"),
        won_deals=("won_deals", "sum"),
        won_value=("won_value", "sum"),
    )
    a, b = st.columns(2)
    with a:
        charts.bar(by_chan.sort_values("won_value", ascending=False),
                   "channel", "won_value", "Won value by channel (deal property)",
                   labels={"channel": "Channel", "won_value": "Won value"})
    with b:
        charts.bar(by_src.sort_values("won_value", ascending=False),
                   "source_channel", "won_value", "Won value by analytics source",
                   labels={"source_channel": "Source", "won_value": "Won value"})
    show_table(by_chan, money=["won_value"])
