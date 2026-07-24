#!/usr/bin/env python3
"""Generate a self-contained HTML snapshot of the 2026 weekly report."""

from datetime import datetime
from html import escape
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.io as pio

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "hubspot_deals.duckdb"
OUTPUT_PATH = ROOT / "out" / "2026_weekly_management_report.html"


def money(value) -> str:
    value = float(value or 0)
    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:.1f}M"
    if abs(value) >= 1_000:
        return f"${value / 1_000:.0f}K"
    return f"${value:,.0f}"


def chart_html(fig, *, include_js=False) -> str:
    fig.update_layout(
        template="plotly_white",
        margin=dict(l=35, r=20, t=55, b=35),
        height=390,
        legend_title_text="",
        font=dict(family="Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"),
    )
    return pio.to_html(
        fig,
        full_html=False,
        include_plotlyjs="inline" if include_js else False,
        config={"displaylogo": False, "responsive": True},
    )


def table_html(df: pd.DataFrame, columns: list[str], money_cols=()) -> str:
    if df.empty:
        return '<div class="empty">No rows for this section.</div>'
    shown = df[columns].copy()
    for col in money_cols:
        shown[col] = shown[col].map(lambda v: "—" if pd.isna(v) else money(v))
    shown.columns = [c.replace("_", " ").title() for c in shown.columns]
    return shown.to_html(index=False, escape=True, classes="data-table", border=0)


def main() -> Path:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    calendar = con.execute("SELECT * FROM rpt_weekly_calendar ORDER BY week_start").fetchdf()
    moves = con.execute("SELECT * FROM rpt_weekly_stage_changes").fetchdf()
    activity = con.execute("SELECT * FROM rpt_weekly_deal_activity").fetchdf()
    activity_quality = con.execute("SELECT * FROM rpt_activity_data_quality").fetchdf()
    readiness = con.execute("""
        SELECT r.*, COALESCE(o.name, 'Unassigned') AS owner_name
        FROM rpt_deal_weekly_review r
        LEFT JOIN dim_owners o ON o.owner_id = r.deal_owner
        WHERE r.snapshot_date = (SELECT MAX(snapshot_date) FROM rpt_deal_weekly_review)
    """).fetchdf()
    leaderboard = con.execute("""
        SELECT l.*, COALESCE(o.name, 'Unassigned') AS rep
        FROM rpt_weekly_rep_leaderboard l
        LEFT JOIN dim_owners o ON o.owner_id = l.deal_owner
    """).fetchdf()
    slippage = con.execute("""
        SELECT s.*, COALESCE(o.name, 'Unassigned') AS rep
        FROM rpt_weekly_slippage s
        LEFT JOIN dim_owners o ON o.owner_id = s.deal_owner
    """).fetchdf()
    con.close()

    active_weeks = moves.groupby("week_start", as_index=False).size()
    latest_detail_week = active_weeks["week_start"].max()
    detail = moves[moves["week_start"] == latest_detail_week].copy()

    movement_trend = (
        moves.groupby(["week_start", "direction"], as_index=False)
        .agg(stage_changes=("deal_id", "size"))
    )
    meeting_trend = (
        activity.groupby("week_start", as_index=False)
        .agg(
            meetings_booked=("meetings_booked", "sum"),
            meetings_scheduled=("meetings_scheduled", "sum"),
            meetings_completed=("meetings_completed", "sum"),
        )
    )
    meeting_trend = (
        calendar[["week_start"]]
        .merge(meeting_trend, on="week_start", how="left")
        .fillna(0)
        .melt(id_vars="week_start", var_name="metric", value_name="meetings")
    )
    pipeline_mix = (
        moves.groupby(["pipeline", "direction"], as_index=False)
        .agg(stage_changes=("deal_id", "size"))
    )
    engagement = (
        readiness.groupby("engagement_health", as_index=False)
        .agg(deals=("deal_id", "nunique"), open_value=("amount_usd", "sum"))
    )

    movement_fig = px.bar(
        movement_trend,
        x="week_start",
        y="stage_changes",
        color="direction",
        title="Stage movements by week and direction",
        labels={"week_start": "Week", "stage_changes": "Changes"},
    )
    meeting_fig = px.line(
        meeting_trend,
        x="week_start",
        y="meetings",
        color="metric",
        markers=True,
        title="Meeting activity by week",
        labels={"week_start": "Week", "meetings": "Meetings"},
    )
    pipeline_fig = px.bar(
        pipeline_mix,
        x="pipeline",
        y="stage_changes",
        color="direction",
        title="2026 movement mix by pipeline",
        labels={"stage_changes": "Changes", "pipeline": "Pipeline"},
    )
    engagement_fig = px.bar(
        engagement,
        x="engagement_health",
        y="deals",
        color="engagement_health",
        title="Current open deals by engagement health",
        labels={"engagement_health": "Engagement", "deals": "Deals"},
    )

    stage_changes = len(moves)
    changed_deals = moves["deal_id"].nunique()
    scheduled = int(activity["meetings_scheduled"].sum())
    logged = int(activity["activities_logged"].sum())
    booked = int(activity["meetings_booked"].sum())
    current_value = readiness["amount_usd"].sum()
    amount_coverage = int(moves["amount_at_change_usd"].notna().sum())
    completeness = readiness["data_completeness_pct"].mean()
    quality = activity_quality.iloc[0]
    bulk_weeks = sorted(moves.loc[moves["is_bulk_change_week"], "week_start"].unique())
    bulk_text = ", ".join(str(pd.Timestamp(w).date()) for w in bulk_weeks)

    # ---- Weekly leaderboard + signals (latest leaderboard week) --------------
    lb_week_start = leaderboard["week_start"].max() if not leaderboard.empty else None
    lb_latest = (
        leaderboard[leaderboard["week_start"] == lb_week_start]
        .sort_values("rank_in_week").copy()
        if lb_week_start is not None else pd.DataFrame()
    )
    slip_latest = (
        slippage[slippage["week_start"] == lb_week_start].copy()
        if (not slippage.empty and lb_week_start is not None) else pd.DataFrame()
    )
    bookings_won = lb_latest["bookings_won_usd"].sum() if not lb_latest.empty else 0
    pipeline_created = lb_latest["pipeline_created_usd"].sum() if not lb_latest.empty else 0
    net_progressions = int(lb_latest["net_progressions"].sum()) if not lb_latest.empty else 0
    slipped_risk = slip_latest["weighted_amount"].sum() if not slip_latest.empty else 0
    regressions = detail[detail["direction"].isin(["BACKWARD", "STALLED"])].copy()

    lb_chart_html = ""
    if not lb_latest.empty:
        lb_fig = px.bar(
            lb_latest.head(15), x="rep", y="composite_score",
            title="Composite score by rep",
            labels={"rep": "Rep", "composite_score": "Composite score"},
        )
        lb_chart_html = f'<div class="card">{chart_html(lb_fig)}</div>'

    slip_note = (
        ""
        if not slippage.empty else
        '<p class="section-note">Week-over-week slippage is still accruing history '
        '(needs ≥2 weekly snapshots of fact_deal_weekly_snapshot). Until then use '
        'the overdue-close-date count in readiness — that is overdue, not a this-week push.</p>'
    )

    detail = detail.merge(
        readiness[["deal_id", "owner_name"]].drop_duplicates("deal_id"),
        on="deal_id",
        how="left",
    )
    detail["transition"] = (
        detail["from_stage_name"].fillna("Unknown")
        + " → "
        + detail["to_stage_name"].fillna("Unknown")
    )
    detail["changed_at"] = pd.to_datetime(detail["changed_at"]).dt.strftime("%Y-%m-%d %H:%M")

    readiness_table = readiness.sort_values("priority_rank").head(25).copy()
    readiness_table["close_date"] = pd.to_datetime(
        readiness_table["close_date"], errors="coerce"
    ).dt.strftime("%Y-%m-%d")

    style = """
    :root { --ink:#172033; --muted:#667085; --line:#e4e7ec; --blue:#2563eb;
            --navy:#0f2747; --bg:#f5f7fb; --card:#fff; --amber:#b54708; }
    * { box-sizing:border-box; }
    body { margin:0; color:var(--ink); background:var(--bg); font-family:Inter,-apple-system,
           BlinkMacSystemFont,"Segoe UI",sans-serif; }
    .hero { padding:38px 42px 34px; color:white; background:linear-gradient(125deg,#0f2747,#245ba7); }
    .hero h1 { margin:0 0 8px; font-size:32px; letter-spacing:-.02em; }
    .hero p { margin:0; opacity:.82; }
    .container { max-width:1500px; margin:0 auto; padding:28px 32px 60px; }
    .notice { background:#fff8eb; color:#7a2e0e; border:1px solid #fedf89; border-radius:10px;
              padding:13px 16px; margin-bottom:20px; }
    .kpis { display:grid; grid-template-columns:repeat(4,minmax(150px,1fr)); gap:14px; margin:20px 0; }
    .kpi,.card { background:var(--card); border:1px solid var(--line); border-radius:12px;
                 box-shadow:0 1px 2px rgba(16,24,40,.04); }
    .kpi { padding:18px; }
    .kpi .label { color:var(--muted); font-size:12px; font-weight:650; text-transform:uppercase; }
    .kpi .value { margin-top:7px; font-size:25px; font-weight:750; }
    .grid { display:grid; grid-template-columns:1fr 1fr; gap:18px; margin:18px 0; }
    .card { padding:12px; overflow:hidden; }
    h2 { margin:34px 0 14px; font-size:21px; }
    .section-note { color:var(--muted); margin:-8px 0 15px; }
    .table-wrap { overflow:auto; background:white; border:1px solid var(--line); border-radius:12px; }
    .data-table { width:100%; border-collapse:collapse; font-size:13px; }
    .data-table th { position:sticky; top:0; text-align:left; background:#f2f4f7; color:#344054;
                     padding:11px 12px; white-space:nowrap; }
    .data-table td { padding:10px 12px; border-top:1px solid #eef0f3; vertical-align:top; }
    .data-table tr:hover td { background:#f8fbff; }
    .empty { padding:25px; color:var(--muted); }
    .footer { color:var(--muted); font-size:12px; margin-top:28px; }
    @media(max-width:1000px){ .kpis{grid-template-columns:repeat(2,1fr)} .grid{grid-template-columns:1fr} }
    """

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>2026 Weekly Management Report</title><style>{style}</style></head>
<body><header class="hero"><h1>2026 Weekly Management Report</h1>
<p>Historical stage and meeting events through {escape(str(calendar['report_end'].max()))} · Current readiness shown separately</p></header>
<main class="container">
<div class="notice"><strong>Data coverage.</strong> Activity creation time {quality['created_at_coverage_pct']:.1f}% · one-deal attribution {quality['deal_attribution_pct']:.1f}% · meeting outcome {quality['meeting_outcome_coverage_pct']:.1f}% · amount at change {amount_coverage}/{stage_changes}. Possible bulk-change weeks: {escape(bulk_text)}.</div>
<section class="kpis">
  <div class="kpi"><div class="label">Stage changes</div><div class="value">{stage_changes:,}</div></div>
  <div class="kpi"><div class="label">Deals changed</div><div class="value">{changed_deals:,}</div></div>
  <div class="kpi"><div class="label">Activities logged</div><div class="value">{logged:,}</div></div>
  <div class="kpi"><div class="label">Meetings booked</div><div class="value">{booked:,}</div></div>
  <div class="kpi"><div class="label">Scheduled meetings</div><div class="value">{scheduled:,}</div></div>
  <div class="kpi"><div class="label">Current deals</div><div class="value">{len(readiness):,}</div></div>
  <div class="kpi"><div class="label">Current open value</div><div class="value">{money(current_value)}</div></div>
  <div class="kpi"><div class="label">Avg completeness</div><div class="value">{completeness:.0f}%</div></div>
</section>
<h2>2026 overview</h2><div class="grid">
  <div class="card">{chart_html(movement_fig, include_js=True)}</div>
  <div class="card">{chart_html(meeting_fig)}</div>
  <div class="card">{chart_html(pipeline_fig)}</div>
  <div class="card">{chart_html(engagement_fig)}</div>
</div>
<h2>Rep leaderboard · {escape(str(lb_week_start))}</h2>
<p class="section-note">Composite score = percentile-ranked blend of bookings won (40%), pipeline created (25%), net stage progressions (20%) and win rate (15%), across reps for the week. Low-volume reps (&lt;3 closed deals) have win rate shrunk to the team median.</p>
<section class="kpis">
  <div class="kpi"><div class="label">Bookings won</div><div class="value">{money(bookings_won)}</div></div>
  <div class="kpi"><div class="label">Pipeline created</div><div class="value">{money(pipeline_created)}</div></div>
  <div class="kpi"><div class="label">Net progressions</div><div class="value">{net_progressions:+,}</div></div>
  <div class="kpi"><div class="label">Slipped $ at risk</div><div class="value">{money(slipped_risk)}</div></div>
</section>
<div class="grid">
  <div class="table-wrap">{table_html(lb_latest, ['rank_in_week','rep','composite_score','bookings_won_usd','pipeline_created_usd','net_progressions','deals_won','deals_created','win_rate','low_volume'], ['bookings_won_usd','pipeline_created_usd'])}</div>
  {lb_chart_html}
</div>
<h2>Weekly signals · {escape(str(lb_week_start))}</h2>
{slip_note}
<h3 style="margin:6px 0 8px;font-size:16px;">Slipped deals — close date pushed out this week</h3>
<div class="table-wrap">{table_html(slip_latest.sort_values('weighted_amount', ascending=False) if not slip_latest.empty else slip_latest, ['dealname','rep','pipeline','prev_close_date','close_date','days_slipped','out_of_quarter','amount_usd','weighted_amount','country'], ['amount_usd','weighted_amount'])}</div>
<h3 style="margin:18px 0 8px;font-size:16px;">Stage regressions &amp; stalls this week</h3>
<div class="table-wrap">{table_html(regressions.sort_values('changed_at', ascending=False) if not regressions.empty else regressions, ['changed_at','dealname','owner_name','pipeline','from_stage_name','to_stage_name','direction','current_amount_usd','country'], ['current_amount_usd'])}</div>
<h2>Latest week with stage movement · {escape(str(latest_detail_week))}</h2>
<p class="section-note">Reason is not inferred. Context is the latest linked activity in the preceding seven days. Geography is current account geography.</p>
<div class="table-wrap">{table_html(detail.sort_values('changed_at', ascending=False), ['changed_at','dealname','owner_name','pipeline','country','transition','direction','amount_at_change_usd','current_amount_usd','reason_status','context_activity_type'], ['amount_at_change_usd','current_amount_usd'])}</div>
<h2>Current deal-readiness action list</h2>
<p class="section-note">Current state only — not back-projected into historical weeks and not a synthetic close probability.</p>
<div class="table-wrap">{table_html(readiness_table, ['priority_rank','dealname','owner_name','pipeline','country','dealstage_name','amount_usd','probability','close_date','activities_7d','days_since_last_activity','data_completeness_pct','engagement_health','attention_reason'], ['amount_usd'])}</div>
<div class="footer">Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} from {escape(str(DB_PATH))}. This HTML is self-contained and read-only.</div>
</main></body></html>"""

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(html, encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH} ({OUTPUT_PATH.stat().st_size / 1_000_000:.1f} MB)")
    return OUTPUT_PATH


if __name__ == "__main__":
    main()
