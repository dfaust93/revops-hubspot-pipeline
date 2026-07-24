"""2026 weekly management prototype: history plus current deal readiness."""

import pandas as pd
import streamlit as st

from dashboard_app import charts, data
from dashboard_app.labels import pretty, show_table

st.set_page_config(page_title="Weekly Management Report", page_icon="📋", layout="wide")
st.title("📋 Weekly Management Report")
st.caption(
    "Accurate 2026 stage and activity events by ISO week, with current-state deal "
    "readiness kept separate from history."
)

try:
    calendar = data.table("rpt_weekly_calendar")
    moves = data.table("rpt_weekly_stage_changes")
    activity = data.table("rpt_weekly_deal_activity")
    readiness = data.table("rpt_deal_weekly_review")
except Exception:
    st.warning(
        "Weekly prototype tables are not built yet. Stop the dashboard process, "
        "then run the progression pipeline and reload this page."
    )
    st.stop()

try:
    activity_quality = data.table("rpt_activity_data_quality")
except Exception:
    activity_quality = pd.DataFrame()

try:
    leaderboard = data.table("rpt_weekly_rep_leaderboard")
except Exception:
    leaderboard = pd.DataFrame()

try:
    slippage = data.table("rpt_weekly_slippage")
except Exception:
    slippage = pd.DataFrame()

if calendar.empty:
    st.warning("No 2026 reporting weeks are available. Run the progression pipeline.")
    st.stop()

# ---- Shared report controls -------------------------------------------------
calendar = calendar.sort_values("week_start").reset_index(drop=True)
calendar["week_label"] = calendar.apply(
    lambda r: (
        f"{r['iso_week']} · {r['report_start']} to {r['report_end']}"
        + (" · partial" if r["is_partial"] else "")
    ),
    axis=1,
)
week_label = st.sidebar.selectbox(
    "Reporting week", calendar["week_label"].tolist(), index=len(calendar) - 1,
    key="weekly_report_week",
)
selected_week = calendar.loc[calendar["week_label"] == week_label, "week_start"].iloc[0]

st.sidebar.header("Management filters")
pipeline_values = sorted(
    set(moves.get("pipeline", pd.Series(dtype=str)).dropna())
    | set(activity.get("pipeline", pd.Series(dtype=str)).dropna())
    | set(readiness.get("pipeline", pd.Series(dtype=str)).dropna())
)
pipeline_display = {pretty(p): p for p in pipeline_values}
selected_pipeline_labels = st.sidebar.multiselect(
    "Pipeline", sorted(pipeline_display), key="weekly_report_pipelines"
)
selected_pipelines = [pipeline_display[p] for p in selected_pipeline_labels]

owner_map = data.owner_name_map()
owner_ids = sorted(
    set(moves.get("deal_owner", pd.Series(dtype=str)).dropna())
    | set(activity.get("deal_owner", pd.Series(dtype=str)).dropna())
    | set(readiness.get("deal_owner", pd.Series(dtype=str)).dropna())
)
owner_display = {owner_map.get(owner_id, "Unassigned"): owner_id for owner_id in owner_ids}
selected_owner_names = st.sidebar.multiselect(
    "Owner", sorted(owner_display), key="weekly_report_owners"
)
selected_owners = [owner_display[name] for name in selected_owner_names]

countries = sorted(
    set(moves.get("country", pd.Series(dtype=str)).dropna())
    | set(activity.get("country", pd.Series(dtype=str)).dropna())
    | set(readiness.get("country", pd.Series(dtype=str)).dropna())
)
selected_countries = st.sidebar.multiselect(
    "Current account country", countries, key="weekly_report_countries"
)
directions = sorted(moves.get("direction", pd.Series(dtype=str)).dropna().unique())
selected_directions = st.sidebar.multiselect(
    "Movement direction", directions, key="weekly_report_directions"
)
stages = sorted(moves.get("to_stage_name", pd.Series(dtype=str)).dropna().unique())
selected_stages = st.sidebar.multiselect(
    "Destination/current stage", stages, key="weekly_report_stages"
)


def apply_common_filters(df: pd.DataFrame, *, current_stage_col: str | None = None) -> pd.DataFrame:
    out = df
    if selected_pipelines and "pipeline" in out:
        out = out[out["pipeline"].isin(selected_pipelines)]
    if selected_owners and "deal_owner" in out:
        out = out[out["deal_owner"].isin(selected_owners)]
    if selected_countries and "country" in out:
        out = out[out["country"].isin(selected_countries)]
    if selected_directions:
        if "direction" in out:
            out = out[out["direction"].isin(selected_directions)]
        elif "last_stage_move_direction" in out:
            out = out[out["last_stage_move_direction"].isin(selected_directions)]
    if selected_stages:
        stage_col = current_stage_col or ("to_stage_name" if "to_stage_name" in out else None)
        if stage_col:
            out = out[out[stage_col].isin(selected_stages)]
    return out


moves = apply_common_filters(moves)
activity = apply_common_filters(activity)
readiness = apply_common_filters(readiness, current_stage_col="dealstage_name")

# ---- Executive summary (layered report, top band) ---------------------------
lb_week = (
    leaderboard[leaderboard["week_start"] == selected_week].copy()
    if not leaderboard.empty else pd.DataFrame()
)
if selected_owners and not lb_week.empty:
    lb_week = lb_week[lb_week["deal_owner"].isin(selected_owners)]
slip_week = (
    slippage[slippage["week_start"] == selected_week].copy()
    if not slippage.empty else pd.DataFrame()
)
if selected_owners and not slip_week.empty:
    slip_week = slip_week[slip_week["deal_owner"].isin(selected_owners)]

st.subheader(f"Executive summary — {week_label}")
charts.kpi_row([
    ("Bookings won", charts.money(lb_week["bookings_won_usd"].sum() if not lb_week.empty else 0), None),
    ("Pipeline created", charts.money(lb_week["pipeline_created_usd"].sum() if not lb_week.empty else 0), None),
    ("Net stage progressions", f"{int(lb_week['net_progressions'].sum()) if not lb_week.empty else 0:+,}", None),
    ("Slipped $ at risk", charts.money(slip_week["weighted_amount"].sum() if not slip_week.empty else 0), None),
    ("Active reps", f"{lb_week['deal_owner'].nunique() if not lb_week.empty else 0:,}", None),
])
if not lb_week.empty:
    top = lb_week.sort_values("composite_score", ascending=False).head(3)
    top_txt = " · ".join(
        f"{data.owner_name_map().get(r.deal_owner, 'Unassigned')} ({r.composite_score:.0f})"
        for r in top.itertuples()
    )
    st.caption(f"Top reps by composite score: {top_txt}")
if slippage.empty:
    st.caption(
        "Week-over-week slippage is still accruing history (needs ≥2 weekly snapshots). "
        "Until then, use the *overdue close date* count in current readiness — that is "
        "overdue, not a this-week push."
    )
st.divider()

overview_tab, leaderboard_tab, signals_tab, movement_tab, execution_tab = st.tabs(
    ["2026 overview", "Rep leaderboard", "Weekly signals",
     "Selected-week stage movements", "Activity & current readiness"]
)

with overview_tab:
    movement_weekly = (
        moves.groupby("week_start", as_index=False)
        .agg(
            stage_changes=("deal_id", "size"),
            deals_changed=("deal_id", "nunique"),
            changed_value_usd=("amount_at_change_usd", "sum"),
        )
        if not moves.empty else pd.DataFrame(columns=["week_start", "stage_changes", "deals_changed", "changed_value_usd"])
    )
    activity_weekly = (
        activity.groupby("week_start", as_index=False)
        .agg(
            activities_logged=("activities_logged", "sum"),
            meetings_booked=("meetings_booked", "sum"),
            meetings_scheduled=("meetings_scheduled", "sum"),
            meetings_completed=("meetings_completed", "sum"),
        )
        if not activity.empty else pd.DataFrame(columns=[
            "week_start", "activities_logged", "meetings_booked",
            "meetings_scheduled", "meetings_completed",
        ])
    )
    trend = (
        calendar[["week_start", "iso_week", "is_partial"]]
        .merge(movement_weekly, on="week_start", how="left")
        .merge(activity_weekly, on="week_start", how="left")
        .fillna(0)
    )

    value_coverage = int(moves["amount_at_change_usd"].notna().sum()) if not moves.empty else 0
    charts.kpi_row([
        ("2026 stage changes", f"{int(trend['stage_changes'].sum()):,}", None),
        ("Deals changed", f"{int(moves['deal_id'].nunique()) if not moves.empty else 0:,}", None),
        ("Value moved", charts.money(trend["changed_value_usd"].sum()), None),
        ("Activities logged", f"{int(trend['activities_logged'].sum()):,}", None),
        ("Scheduled meetings", f"{int(trend['meetings_scheduled'].sum()):,}", None),
    ])
    st.caption(
        f"Historical amount coverage: {value_coverage}/{len(moves)} movements. "
        "Activity coverage and attribution health are shown below."
    )

    if not activity_quality.empty:
        q = activity_quality.iloc[0]
        charts.kpi_row([
            ("Activity creation-time coverage", f"{q['created_at_coverage_pct']:.1f}%", None),
            ("Deal attribution coverage", f"{q['deal_attribution_pct']:.1f}%", None),
            ("Ambiguous activities", f"{int(q['ambiguous_activities']):,}", None),
            ("Unlinked activities", f"{int(q['unlinked_activities']):,}", None),
            ("Meeting outcome coverage", f"{q['meeting_outcome_coverage_pct']:.1f}%", None),
        ])
        if q["created_at_coverage_pct"] < 95:
            st.warning(
                "Creation-time coverage is below 95%; logged/booked trends are incomplete "
                "until the full activity backfill finishes."
            )
        if int(q["email_activities"]) == 0:
            st.warning("No email activity records are loaded; email execution metrics are unavailable.")

    left, right = st.columns(2)
    with left:
        charts.line(trend, "week_start", "stage_changes", "Stage changes by week")
    with right:
        charts.line(trend, "week_start", "changed_value_usd", "USD value moved by week")

    meeting_trend = trend.melt(
        id_vars=["week_start"],
        value_vars=["meetings_booked", "meetings_scheduled", "meetings_completed"],
        var_name="meeting_metric", value_name="meetings",
    )
    activity_trend = trend.melt(
        id_vars=["week_start"],
        value_vars=["activities_logged"],
        var_name="activity_metric", value_name="activities",
    )
    left, right = st.columns(2)
    with left:
        charts.line(
            activity_trend, "week_start", "activities", "New CRM activity records by week",
            color="activity_metric",
        )
    with right:
        charts.line(
            meeting_trend, "week_start", "meetings", "Meeting activity by week",
            color="meeting_metric",
        )

    anomaly_weeks = sorted(moves.loc[moves["is_bulk_change_week"], "week_start"].unique()) if not moves.empty else []
    if anomaly_weeks:
        st.warning(
            "Possible bulk CRM-change weeks: "
            + ", ".join(str(pd.Timestamp(w).date()) for w in anomaly_weeks)
            + ". Review these separately from normal sales motion."
        )

with leaderboard_tab:
    st.caption(
        "Composite score = percentile-ranked blend of bookings won (40%), pipeline "
        "created (25%), net stage progressions (20%) and win rate (15%), computed "
        "across reps for the selected week. Low-volume reps (<3 closed deals) have "
        "win rate shrunk to the team median."
    )
    if lb_week.empty:
        st.info("No leaderboard rows for the selected week and filters.")
    else:
        lb_show = lb_week.assign(rep=data.owner_names(lb_week["deal_owner"]))
        lb_show = lb_show.sort_values("rank_in_week")
        show_table(
            lb_show[[
                "rank_in_week", "rep", "composite_score", "bookings_won_usd",
                "pipeline_created_usd", "net_progressions", "deals_won",
                "deals_created", "win_rate", "low_volume",
                "pct_bookings", "pct_pipeline_created", "pct_net_progressions",
                "pct_win_rate",
            ]],
            money=["bookings_won_usd", "pipeline_created_usd"],
            pct=["win_rate", "pct_bookings", "pct_pipeline_created",
                 "pct_net_progressions", "pct_win_rate"],
        )
        charts.bar(
            lb_show.head(15), "rep", "composite_score", "Composite score by rep",
            labels={"composite_score": "Composite score"},
        )

with signals_tab:
    week_moves = moves[moves["week_start"] == selected_week].copy() if not moves.empty else pd.DataFrame()

    st.markdown("**⏳ Slipped deals** — close date pushed out this week")
    if slippage.empty:
        st.info(
            "Slippage history is still accruing (needs ≥2 weekly snapshots of "
            "fact_deal_weekly_snapshot). This becomes populated once a second weekly "
            "snapshot lands. It is distinct from *overdue* deals shown in readiness."
        )
    elif slip_week.empty:
        st.info("No close-date slips detected for the selected week and filters.")
    else:
        slip_show = slip_week.assign(rep=data.owner_names(slip_week["deal_owner"]))
        st.caption(
            f"{len(slip_show)} deals slipped · "
            f"{int(slip_show['out_of_quarter'].sum())} pushed out of quarter · "
            f"{charts.money(slip_show['weighted_amount'].sum())} weighted at risk"
        )
        show_table(
            slip_show.sort_values("weighted_amount", ascending=False)[[
                "dealname", "rep", "pipeline", "prev_close_date", "close_date",
                "days_slipped", "out_of_quarter", "amount_usd", "weighted_amount",
                "country",
            ]],
            money=["amount_usd", "weighted_amount"],
            date=["prev_close_date", "close_date"],
        )

    st.divider()
    st.markdown("**↩️ Stage regressions & stalls** — backward or stalled moves this week")
    regressions = (
        week_moves[week_moves["direction"].isin(["BACKWARD", "STALLED"])].copy()
        if not week_moves.empty else pd.DataFrame()
    )
    if regressions.empty:
        st.info("No stage regressions or stalls for the selected week and filters.")
    else:
        regressions["rep"] = data.owner_names(regressions["deal_owner"])
        show_table(
            regressions.sort_values("changed_at", ascending=False)[[
                "changed_at", "dealname", "rep", "pipeline", "from_stage_name",
                "to_stage_name", "direction", "current_amount_usd", "country",
            ]],
            money=["current_amount_usd"],
            date=["changed_at"],
        )

    st.divider()
    st.markdown("**➕ New pipeline created** — net-new deals by rep this week")
    if lb_week.empty or lb_week["deals_created"].sum() == 0:
        st.info("No new pipeline was created in the selected week and filters.")
    else:
        newpipe = lb_week[lb_week["deals_created"] > 0].assign(
            rep=data.owner_names(lb_week.loc[lb_week["deals_created"] > 0, "deal_owner"])
        )
        show_table(
            newpipe.sort_values("pipeline_created_usd", ascending=False)[[
                "rep", "deals_created", "pipeline_created_usd",
            ]],
            money=["pipeline_created_usd"],
        )

with movement_tab:
    selected_moves = moves[moves["week_start"] == selected_week].copy()
    if selected_moves.empty:
        st.info("No stage movements match the selected week and filters.")
    else:
        selected_moves["owner_name"] = data.owner_names(selected_moves["deal_owner"])
        amount_coverage = int(selected_moves["amount_at_change_usd"].notna().sum())
        context_coverage = int(selected_moves["context_activity_at"].notna().sum())
        charts.kpi_row([
            ("Stage changes", f"{len(selected_moves):,}", None),
            ("Deals changed", f"{selected_moves['deal_id'].nunique():,}", None),
            ("Value at change", charts.money(selected_moves["amount_at_change_usd"].sum()), None),
            ("Forward", f"{int((selected_moves['direction'] == 'FORWARD').sum()):,}", None),
            ("Terminal", f"{int((selected_moves['direction'] == 'TERMINAL').sum()):,}", None),
        ])
        if selected_moves["is_bulk_change_week"].any():
            st.warning("This week exceeds the bulk-change threshold and may include CRM reclassification.")
        st.caption(
            f"Amount-at-change coverage {amount_coverage}/{len(selected_moves)} · "
            f"Prior activity context {context_coverage}/{len(selected_moves)} · "
            "Geography is the current account geography, not historical geography."
        )

        by_pipeline = (
            selected_moves.groupby(["pipeline", "direction"], as_index=False)
            .agg(stage_changes=("deal_id", "size"))
        )
        charts.bar(
            by_pipeline, "pipeline", "stage_changes", "Stage movement by pipeline",
            color="direction", labels={"stage_changes": "Changes"},
        )
        show_table(
            selected_moves.sort_values("changed_at", ascending=False)[[
                "changed_at", "dealname", "owner_name", "pipeline", "country",
                "from_stage_name", "to_stage_name", "direction",
                "amount_at_change_usd", "current_amount_usd", "reason_status",
                "context_activity_type", "context_activity_at", "context_activity_subject",
            ]],
            money=["amount_at_change_usd", "current_amount_usd"],
            date=["changed_at", "context_activity_at"],
        )

with execution_tab:
    selected_activity = activity[activity["week_start"] == selected_week].copy()
    if selected_activity.empty:
        st.info(
            "No activity rows match this week and filters. If booked/logged counts are "
            "unexpectedly zero, run the required full activity backfill."
        )
    else:
        linked_logged = int(selected_activity.loc[
            selected_activity["association_status"].isin(["Direct", "Inferred"]),
            "activities_logged",
        ].sum())
        total_logged = int(selected_activity["activities_logged"].sum())
        linkage = 100 * linked_logged / total_logged if total_logged else 0
        touched = selected_activity.loc[
            selected_activity["association_status"].isin(["Direct", "Inferred"])
            & (selected_activity["activities_logged"] > 0),
            "deal_id",
        ].nunique()
        charts.kpi_row([
            ("Activities logged", f"{total_logged:,}", None),
            ("Deals touched", f"{touched:,}", None),
            ("Meetings booked", f"{int(selected_activity['meetings_booked'].sum()):,}", None),
            ("Meetings scheduled", f"{int(selected_activity['meetings_scheduled'].sum()):,}", None),
            ("Meetings completed", f"{int(selected_activity['meetings_completed'].sum()):,}", None),
        ])
        status_totals = selected_activity.groupby("association_status")[
            "activities_logged"
        ].sum().to_dict()
        st.caption(
            f"Attribution coverage for newly logged activity: {linkage:.1f}% · "
            f"Direct {int(status_totals.get('Direct', 0)):,} · "
            f"Inferred {int(status_totals.get('Inferred', 0)):,} · "
            f"Ambiguous {int(status_totals.get('Ambiguous', 0)):,} · "
            f"Unlinked {int(status_totals.get('Unlinked', 0)):,}"
        )
        show_table(
            selected_activity.sort_values("activities_logged", ascending=False)[[
                "dealname", "pipeline", "country", "association_status",
                "calls_logged", "emails_logged", "notes_logged", "tasks_logged",
                "meetings_booked", "meetings_scheduled", "meetings_completed",
                "activities_logged",
            ]]
        )

    st.divider()
    st.subheader("Current deal readiness — not historical")
    st.caption(
        "This section always reflects the latest deal state. It is intentionally "
        "not back-projected into the selected historical week."
    )
    if readiness.empty:
        st.info("No current open or stalled deals match the filters.")
    else:
        readiness = readiness.assign(owner_name=data.owner_names(readiness["deal_owner"]))
        cold = int(readiness["engagement_health"].isin(["GOING COLD", "NO ACTIVITY"]).sum())
        charts.kpi_row([
            ("Current deals", f"{len(readiness):,}", None),
            ("Current open value", charts.money(readiness["amount_usd"].sum()), None),
            ("Avg completeness", f"{readiness['data_completeness_pct'].mean():.0f}%", None),
            ("Overdue close dates", f"{int(readiness['is_close_date_overdue'].sum()):,}", None),
            ("Cold / no activity", f"{cold:,}", None),
        ])
        show_table(
            readiness.sort_values("priority_rank").head(100)[[
                "priority_rank", "dealname", "owner_name", "pipeline", "country",
                "dealstage_name", "amount_usd", "probability", "close_date",
                "is_close_date_overdue", "activities_7d", "meetings_7d",
                "stage_moved_7d", "days_since_last_activity",
                "data_completeness_pct", "missing_fields", "engagement_health",
                "attention_reason",
            ]],
            money=["amount_usd"],
            pct=["probability", "data_completeness_pct"],
            date=["close_date"],
        )

with st.expander("Definitions and limitations"):
    st.markdown(
        "- **Stage changes** exclude initial stage creation.\n"
        "- **Value at change** comes only from HubSpot amount history; missing history stays blank.\n"
        "- **Reason** is never inferred. The preceding linked activity is context only.\n"
        "- **New data logged** means newly created CRM activity records, not deal-field edits.\n"
        "- **Meetings booked** use activity creation time; **scheduled** uses meeting start; "
        "**completed** requires outcome `COMPLETED`.\n"
        "- **Current readiness** is current-state CRM hygiene and momentum, not a synthetic close probability."
    )
