"""Human-readable labels: pipeline display names + friendly column headers.

Keeps raw DB values internally (for filtering/joining) and only prettifies at the
presentation edge. show_table() is the single rendering helper every page uses so
formatting stays consistent.
"""

import pandas as pd
import streamlit as st

# Raw pipeline value -> clean display label. Raw stays the join/filter key.
PIPELINE_DISPLAY = {
    "Brightline Analytics Pte. Ltd. Sales Pipeline": "Brightline Analytics",
    "Beta": "Beta",
    "Custom AI Scoring": "Custom AI Scoring",
    "Custom Projects": "Custom Projects",
    "Pulse": "Pulse",
    "Vantage": "Vantage",
    "Vantage PH": "Vantage (PH)",
    "Vantage PMF": "Vantage (PMF)",
    "Apex Scoring": "Apex Scoring",
    "ScoreCard": "ScoreCard",
    "ScoreCard PH": "ScoreCard (PH)",
    "pulse PH": "Pulse (PH)",
    "pulse TH": "Pulse (TH)",
}
_PRETTY_TO_RAW = {v: k for k, v in PIPELINE_DISPLAY.items()}

# Raw column -> friendly header.
COLUMN_LABELS = {
    "pipeline": "Pipeline", "stage_label": "Stage", "stage_name": "Stage",
    "dealstage_name": "Stage", "stage_order": "Order", "canonical_order": "Order",
    "deal_owner": "Owner", "owner_name": "Owner", "dealname": "Deal",
    "amount": "Amount", "total_amount": "Total Amount", "avg_amount": "Avg Amount",
    "amount_at_change_usd": "Value at Change (USD)",
    "current_amount_usd": "Current Value (USD)",
    "deal_count": "Deals", "total_deals": "Deals", "deals_measured": "Deals Measured",
    "open_deals": "Open", "closed_deals": "Closed",
    "deals_won": "Won", "deals_lost": "Lost", "won_deals": "Won",
    "win_rate": "Win Rate %", "win_rate_pct": "Win Rate %",
    "pipeline_value": "Pipeline Value", "total_pipeline_value": "Pipeline Value",
    "won_value": "Won Value", "lost_value": "Lost Value", "avg_deal_size": "Avg Deal Size",
    "probability_weighted_value": "Weighted Forecast", "raw_pipeline_value": "Raw Pipeline",
    "won_ytd": "Won YTD", "weighted_amount": "Weighted Amount",
    "avg_days_to_close": "Avg Days to Close", "median_close_time": "Median Close (days)",
    "sample_size": "Sample", "median_days_in_stage": "Median Days in Stage",
    "p90_days_in_stage": "P90 Days in Stage", "avg_days_in_stage": "Avg Days in Stage",
    "median_days": "Median Days", "p25_days": "P25 Days", "p75_days": "P75 Days",
    "p90_days": "P90 Days", "step_sequence": "Step", "to_stage_name": "To Stage",
    "from_stage_name": "From Stage", "transition_pct": "Transition %",
    "transition_count": "Transitions", "days_in_current_stage": "Days in Stage",
    "days_since_created": "Days Since Created", "aging_bucket": "Aging Bucket",
    "source_channel": "Source", "first_touch_campaign": "Campaign",
    "probability": "Probability", "create_date": "Created", "close_date": "Close Date",
    "createdate": "Created", "closedate": "Close Date", "snapshot_date": "Snapshot",
    "changed_at": "Changed At", "country": "Current Account Country",
    "reason_status": "Stage-change Reason", "context_activity_at": "Context Activity At",
    "context_activity_type": "Context Activity", "context_activity_subject": "Context Subject",
    "association_status": "Deal Linkage", "activities_logged": "Activities Logged",
    "meetings_booked": "Meetings Booked", "meetings_scheduled": "Meetings Scheduled",
    "meetings_completed": "Meetings Completed", "calls_logged": "Calls Logged",
    "emails_logged": "Emails Logged", "notes_logged": "Notes Logged", "tasks_logged": "Tasks Logged",
    "engagement_health": "Engagement", "last_activity_date": "Last Activity",
    "days_since_last_activity": "Days Since Activity", "last_activity_type": "Last Activity Type",
    "check_id": "Check", "severity": "Severity", "scope": "Scope", "status": "Status",
    "fail_pct": "Fail %", "threshold_pct": "Threshold %", "failing_count": "Failing",
    "total_count": "Total", "gate": "Gate", "is_metric_grade": "Metric-grade",
}


def pretty(name) -> str:
    if name is None:
        return ""
    return PIPELINE_DISPLAY.get(str(name), str(name))


def to_raw(display) -> str:
    """Map a pretty pipeline label back to its raw DB value (for filtering)."""
    return _PRETTY_TO_RAW.get(display, display)


def _header(col: str) -> str:
    return COLUMN_LABELS.get(col, col.replace("_", " ").title())


def show_table(df: pd.DataFrame, money=(), pct=(), date=(), **kwargs):
    """Render a DataFrame with friendly headers, pretty pipelines, $/%/date formatting."""
    disp = df.copy()
    if "pipeline" in disp.columns:
        disp["pipeline"] = disp["pipeline"].map(pretty)
    rename = {c: _header(c) for c in disp.columns}
    disp = disp.rename(columns=rename)

    cfg = {}
    for c in money:
        if c in rename:
            cfg[rename[c]] = st.column_config.NumberColumn(format="$%d")
    for c in pct:
        if c in rename:
            cfg[rename[c]] = st.column_config.NumberColumn(format="%.1f%%")
    for c in date:
        if c in rename:
            cfg[rename[c]] = st.column_config.DateColumn(format="YYYY-MM-DD")

    st.dataframe(disp, use_container_width=True, hide_index=True, column_config=cfg, **kwargs)
