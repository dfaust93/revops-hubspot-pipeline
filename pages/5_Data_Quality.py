"""Data Quality — latest DQ run status (all-time) + create-date-filtered coverage."""

import os

import streamlit as st

from dashboard_app import charts, data
from dashboard_app.filters import sidebar_filters
from dashboard_app.labels import show_table

st.set_page_config(page_title="Data Quality", page_icon="✅", layout="wide")
st.title("✅ Data Quality")
f = sidebar_filters()

latest = data.q(
    """SELECT * FROM dq_check_results
       WHERE run_id = (SELECT run_id FROM dq_check_results ORDER BY run_at DESC LIMIT 1)
       ORDER BY status DESC, severity, check_id"""
)
if latest.empty:
    st.info("No DQ runs recorded yet. Run: python -m revops.quality")
    st.stop()

run_at = latest["run_at"].iloc[0]
n_pass = int((latest["status"] == "pass").sum())
n_fail = int((latest["status"] == "fail").sum())
n_gated = int(((latest["status"] == "fail") & latest["gate"] & (latest["severity"] == "error")).sum())

charts.kpi_row([
    ("Checks passing", f"{n_pass}", None),
    ("Checks failing", f"{n_fail}", None),
    ("Gated failures", f"{n_gated}", None),
    ("Last run", str(run_at)[:19], None),
])
if n_gated:
    st.error(f"{n_gated} gated error-severity check(s) failing — pipeline would block under --strict.")
else:
    st.success("No gated error-severity failures.")
st.caption("Check results are all-time (latest run) — the create-date filter does not apply here.")

view = latest.copy()
view.insert(0, "light", view["status"].map(charts.traffic_light))
show_table(
    view[["light", "check_id", "entity", "severity", "scope", "fail_pct", "threshold_pct",
          "failing_count", "total_count", "gate", "status"]],
    pct=["fail_pct", "threshold_pct"],
)

st.subheader("Metric-grade coverage")
deals = f.filter_deals(data.deals_base())
flags = data.table("dq_deal_flags")
flags = flags[flags["deal_id"].isin(set(deals["id"]))] if not flags.empty else flags
total = len(flags)
grade = int(flags["is_metric_grade"].fillna(False).astype(bool).sum()) if total else 0
pct = (100 * grade / total) if total else 0
charts.kpi_row([
    ("Metric-grade deals", f"{grade}/{total}", f"{pct:.0f}%"),
    ("Not metric-grade", f"{total - grade}", None),
])

scorecard = os.path.join(os.path.dirname(os.path.dirname(__file__)), "reports", "dq_scorecard.md")
if os.path.exists(scorecard):
    with st.expander("📄 dq_scorecard.md"):
        with open(scorecard) as fh:
            st.markdown(fh.read())
