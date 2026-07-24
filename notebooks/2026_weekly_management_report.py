# %% [markdown]
# # 2026 Weekly Management Report
# VS Code-friendly version of the notebook. Each `# %%` block is an executable
# cell. Historical event reporting is kept separate from current deal readiness.

# %%
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
from IPython.display import display
try:
    from notebooks.weekly_report_helpers import select_top_movements
except ModuleNotFoundError:  # Running with notebooks/ as the working directory.
    from weekly_report_helpers import select_top_movements

ROOT = Path.cwd()
if not (ROOT / "hubspot_deals.duckdb").exists():
    ROOT = ROOT.parent
DB_PATH = ROOT / "hubspot_deals.duckdb"
assert DB_PATH.exists(), f"Database not found: {DB_PATH}"
con = duckdb.connect(str(DB_PATH), read_only=True)
print(f"Reading {DB_PATH}")

# %% [markdown]
# ## Controls
# Edit these values, then run from this cell downward. Empty lists mean all.

# %%
SELECTED_WEEK = None       # Example: "2026-04-13"; None = latest week
TOP_N = 25                 # Any positive integer; None = all moved deals
PIPELINES = []             # Example: ["Vantage", "Pulse"]
OWNERS = []                # HubSpot owner IDs
COUNTRIES = []             # Example: ["Singapore", "Unknown"]
DIRECTIONS = []            # FORWARD, BACKWARD, STALLED, TERMINAL
DESTINATION_STAGES = []    # Example: ["Closed Won", "Closed Lost"]

# %%
calendar = con.execute(
    "SELECT * FROM rpt_weekly_calendar ORDER BY week_start"
).fetchdf()
moves = con.execute("SELECT * FROM rpt_weekly_stage_changes").fetchdf()
movement_summary = con.execute(
    "SELECT * FROM rpt_weekly_deal_movement_summary"
).fetchdf()
activity = con.execute("SELECT * FROM rpt_weekly_deal_activity").fetchdf()
geography_coverage = con.execute(
    "SELECT * FROM rpt_deal_geography_coverage"
).fetchdf()
readiness = con.execute("""
    SELECT r.*, COALESCE(o.name, 'Unassigned') AS owner_name
    FROM rpt_deal_weekly_review r
    LEFT JOIN dim_owners o ON o.owner_id = r.deal_owner
    WHERE r.snapshot_date = (SELECT MAX(snapshot_date) FROM rpt_deal_weekly_review)
""").fetchdf()
owners = con.execute("SELECT owner_id, name FROM dim_owners ORDER BY name").fetchdf()

selected_week = (
    pd.Timestamp(SELECTED_WEEK)
    if SELECTED_WEEK
    else pd.Timestamp(calendar["week_start"].max())
)
week_row = calendar.loc[
    pd.to_datetime(calendar["week_start"]) == selected_week
].iloc[0]
print(
    f"Selected {week_row['iso_week']}: {week_row['report_start']} "
    f"to {week_row['report_end']}"
    + (" (partial)" if week_row["is_partial"] else "")
)
display(owners)

# %%
def common_filters(df, current=False):
    out = df.copy()
    if PIPELINES and "pipeline" in out:
        out = out[out["pipeline"].isin(PIPELINES)]
    if OWNERS and "deal_owner" in out:
        out = out[out["deal_owner"].isin(OWNERS)]
    if COUNTRIES and "country" in out:
        out = out[out["country"].isin(COUNTRIES)]
    if DIRECTIONS:
        direction_col = "last_stage_move_direction" if current else "direction"
        if direction_col in out:
            out = out[out[direction_col].isin(DIRECTIONS)]
    if DESTINATION_STAGES:
        stage_col = "dealstage_name" if current else "to_stage_name"
        if stage_col in out:
            out = out[out[stage_col].isin(DESTINATION_STAGES)]
    return out


moves_f = common_filters(moves)
activity_f = common_filters(activity)
readiness_f = common_filters(readiness, current=True)

# %% [markdown]
# ## 1. 2026 overview

# %%
movement_weekly = moves_f.groupby("week_start", as_index=False).agg(
    stage_changes=("deal_id", "size"),
    deals_changed=("deal_id", "nunique"),
    changed_value_usd=("amount_at_change_usd", "sum"),
)
activity_weekly = activity_f.groupby("week_start", as_index=False).agg(
    activities_logged=("activities_logged", "sum"),
    meetings_booked=("meetings_booked", "sum"),
    meetings_scheduled=("meetings_scheduled", "sum"),
    meetings_completed=("meetings_completed", "sum"),
)
trend = (
    calendar[["week_start", "iso_week", "is_partial"]]
    .merge(movement_weekly, on="week_start", how="left")
    .merge(activity_weekly, on="week_start", how="left")
    .fillna(0)
)

display(pd.DataFrame({
    "Metric": [
        "Stage changes", "Distinct deals changed", "Value moved (USD)",
        "Activities logged", "Meetings scheduled",
    ],
    "2026 through today": [
        int(trend.stage_changes.sum()), moves_f.deal_id.nunique(),
        trend.changed_value_usd.sum(), int(trend.activities_logged.sum()),
        int(trend.meetings_scheduled.sum()),
    ],
}))
display(geography_coverage[[
    "total_deals", "known_country_deals", "unknown_country_deals",
    "country_coverage_pct",
]])
px.line(
    trend, x="week_start", y=["stage_changes", "deals_changed"],
    markers=True, title="Stage movement by week",
).show()
px.line(
    trend, x="week_start", y="changed_value_usd", markers=True,
    title="USD value moved by week",
).show()
px.line(
    trend, x="week_start",
    y=[
        "activities_logged", "meetings_booked",
        "meetings_scheduled", "meetings_completed",
    ],
    markers=True, title="Activity and meeting history",
).show()

bulk_weeks = (
    moves_f.loc[moves_f.is_bulk_change_week, ["week_start"]]
    .drop_duplicates().sort_values("week_start")
)
if not bulk_weeks.empty:
    print("Possible bulk CRM-change weeks:")
    display(bulk_weeks)

# %% [markdown]
# ## 2. Top X deal movements for the selected week

# %%
week_moves = moves_f[
    pd.to_datetime(moves_f.week_start) == selected_week
].copy()
top_movements = select_top_movements(
    movement_summary, moves_f, selected_week, TOP_N
)
top_movements = top_movements.merge(
    owners, left_on="deal_owner", right_on="owner_id", how="left"
)
display(top_movements[[
    "filtered_value_rank", "dealname", "name", "pipeline", "country",
    "geography_status", "current_amount_usd", "last_amount_at_change_usd",
    "historical_value_status", "week_opening_stage", "week_ending_stage",
    "stage_path_in_week", "movement_count", "direction_summary",
    "stage_path_2026_through_today", "current_stage",
]])

# %% [markdown]
# ### Transition-event detail for audit and reconciliation

# %%
week_moves = week_moves.merge(
    owners, left_on="deal_owner", right_on="owner_id", how="left"
)
display(pd.DataFrame({
    "Metric": [
        "Stage changes", "Deals changed", "Value at change (USD)",
        "Amount coverage", "Prior activity context",
    ],
    "Selected week": [
        len(week_moves), week_moves.deal_id.nunique(),
        week_moves.amount_at_change_usd.sum(),
        week_moves.amount_at_change_usd.notna().sum(),
        week_moves.context_activity_at.notna().sum(),
    ],
}))
if week_moves.is_bulk_change_week.any():
    print("⚠ Possible bulk CRM reclassification week")
display(week_moves.sort_values("changed_at", ascending=False)[[
    "changed_at", "dealname", "name", "pipeline", "country", "geography_status",
    "from_stage_name", "to_stage_name", "direction",
    "amount_at_change_usd", "current_amount_usd", "reason_status",
    "context_activity_type", "context_activity_at", "context_activity_subject",
]])

# %% [markdown]
# ## 3. Selected-week activity

# %%
week_activity = activity_f[
    pd.to_datetime(activity_f.week_start) == selected_week
].copy()
total_logged = int(week_activity.activities_logged.sum())
linked_logged = int(week_activity.loc[
    week_activity.association_status.isin(["Direct", "Inferred"]),
    "activities_logged",
].sum())
deals_touched = week_activity.loc[
    week_activity.association_status.isin(["Direct", "Inferred"])
    & (week_activity.activities_logged > 0),
    "deal_id",
].nunique()
display(pd.DataFrame({
    "Metric": [
        "Activities logged", "Deals touched", "Meetings booked",
        "Meetings scheduled", "Meetings completed", "Linkage coverage %",
    ],
    "Selected week": [
        total_logged, deals_touched, int(week_activity.meetings_booked.sum()),
        int(week_activity.meetings_scheduled.sum()),
        int(week_activity.meetings_completed.sum()),
        round(100 * linked_logged / total_logged, 1) if total_logged else 0,
    ],
}))
display(week_activity.sort_values("activities_logged", ascending=False)[[
    "dealname", "pipeline", "country", "association_status", "calls_logged",
    "emails_logged", "notes_logged", "tasks_logged", "meetings_booked",
    "meetings_scheduled", "meetings_completed", "activities_logged",
]])

# %% [markdown]
# ## 4. Current deal readiness
# This section is always the latest state, not the selected historical week.

# %%
display(pd.DataFrame({
    "Metric": [
        "Current deals", "Open value (USD)", "Average completeness %",
        "Overdue close dates", "Cold / no activity",
    ],
    "Current state": [
        len(readiness_f), readiness_f.amount_usd.sum(),
        readiness_f.data_completeness_pct.mean(),
        int(readiness_f.is_close_date_overdue.sum()),
        int(readiness_f.engagement_health.isin([
            "GOING COLD", "NO ACTIVITY"
        ]).sum()),
    ],
}))
display(readiness_f.sort_values("priority_rank")[[
    "priority_rank", "dealname", "owner_name", "pipeline", "country",
    "dealstage_name", "amount_usd", "probability", "close_date",
    "is_close_date_overdue", "activities_7d", "meetings_7d",
    "stage_moved_7d", "days_since_last_activity", "data_completeness_pct",
    "missing_fields", "engagement_health", "attention_reason",
]].head(100))

# %% [markdown]
# ## Definitions
# - Stage changes exclude `INITIAL`.
# - Missing historical amount remains blank; current amount is separate.
# - Stage-change reason is never inferred. Prior activity is context only.
# - Meetings booked use creation time; scheduled uses start time; completed
#   requires outcome `COMPLETED`.
# - Geography is current account geography.
# - Top X includes deals that moved in the selected week and ranks the filtered
#   result by current USD amount. Historical value remains a separate field.
# - Current readiness is not a synthetic close probability.
