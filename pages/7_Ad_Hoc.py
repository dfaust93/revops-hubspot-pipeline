"""Ad-hoc — quick filtered channel summary."""

import streamlit as st

from dashboard_app import charts, data
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import show_table

st.set_page_config(page_title="Ad-hoc", page_icon="🧪", layout="wide")
st.title("🧪 Ad-hoc")
st.caption("Quick channel summary using all sidebar filters.")

f = sidebar_filters()
m = f.filter_deals(data.deals_base())
if m.empty:
    st.warning("No deals match the current filters.")
    st.stop()

summary = (
    m.assign(channel=m["channel"].fillna("Unknown").replace("", "Unknown"))
    .assign(won_amount=lambda df: df["amount"].where(df["is_won"], 0.0))
    .groupby("channel", as_index=False)
    .agg(
        deal_count=("id", "count"),
        pipeline_value=("amount", "sum"),
        won_deals=("is_won", "sum"),
        lost_deals=("is_lost", "sum"),
        open_deals=("is_open", "sum"),
        stalled_deals=("is_stalled", "sum"),
        won_value=("won_amount", "sum"),
    )
)
summary["win_rate"] = (
    100 * summary["won_deals"] / (summary["won_deals"] + summary["lost_deals"]).replace(0, 1)
).round(1)
summary = summary.sort_values("pipeline_value", ascending=False)

charts.kpi_row([
    ("Deals", f"{int(summary['deal_count'].sum()):,}", None),
    ("Pipeline value", charts.money(summary["pipeline_value"].sum()), None),
    ("Won value", charts.money(summary["won_value"].sum()), None),
    ("Win rate", f"{(100 * summary['won_deals'].sum() / max(summary['won_deals'].sum() + summary['lost_deals'].sum(), 1)):.1f}%", None),
])

charts.bar(summary, "channel", "pipeline_value", "Pipeline value by channel",
           labels={"channel": "Channel", "pipeline_value": "Pipeline value"})

show_table(
    summary,
    money=["pipeline_value", "won_value"],
    pct=["win_rate"],
)
