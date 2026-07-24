"""Smoke test for the Streamlit dashboard's data contract.

Executes the report-table queries each page relies on against the live
hubspot_deals.duckdb (read-only) and asserts the required columns exist and the
tables are non-empty. Catches column-name typos in pages without a browser.

Marked `live` because it needs the real pipeline output, not the synthetic
conftest fixture. Deselect in CI with -m "not live".
"""

import os

import duckdb
import pytest

from dashboard_app import charts, data, labels, metrics

pytestmark = pytest.mark.live

# table -> columns the pages reference
CONTRACT = {
    "rpt_pipeline_health": ["pipeline", "pipeline_value", "won_value", "open_deals",
                            "win_rate_pct", "closed_deals"],
    "rpt_forecast_summary": ["pipeline", "deal_owner", "raw_pipeline_value",
                             "probability_weighted_value", "won_ytd"],
    "rpt_pipeline_velocity": ["avg_days_to_close", "median_close_time", "deals_measured"],
    "rpt_deal_last_activity": ["snapshot_date", "engagement_health", "is_stalled"],
    "dim_deal_geography": ["deal_id", "country_raw", "country", "geography_basis",
                           "geography_status"],
    "rpt_deal_geography_coverage": ["total_deals", "known_country_deals",
                                    "unknown_country_deals", "country_coverage_pct"],
    "rpt_deal_activity_metrics": ["deal_id", "deal_outcome", "country",
                                  "geography_status", "activity_records_logged",
                                  "customer_touches", "last_customer_touch_at",
                                  "engagement_health"],
    "rpt_activity_summary": ["week_start", "activity_type", "records_created",
                             "customer_touches", "deal_attribution_pct"],
    "rpt_activity_by_stage": ["pipeline", "dealstage_name", "stage_match_status",
                              "deals_entered_stage", "deals_touched",
                              "customer_touches"],
    "rpt_win_loss_activities": ["pipeline", "deal_outcome", "cohort_definition",
                                "num_deals", "customer_touch_coverage_pct"],
    "rpt_engagement_correlation": ["pipeline", "customer_touch_band", "closed_deals",
                                   "win_rate_closed_pct", "is_small_sample"],
    "rpt_deal_stage_aging": ["is_stale", "is_slipped", "aging_bucket",
                             "days_in_current_stage", "dealname", "deal_owner"],
    "rpt_stage_dwell_time": ["pipeline", "stage_name", "stage_order",
                             "median_days_in_stage", "p90_days_in_stage", "sample_size"],
    "rpt_stage_conversion_rates": ["direction", "from_stage_name", "to_stage_name",
                                   "transition_pct"],
    "mv_stage_velocity_benchmarks": ["pipeline", "to_stage_name", "median_days"],
    "rpt_owner_performance": ["owner_name", "total_deals", "deals_won", "deals_lost",
                              "total_pipeline_value", "won_value"],
    "rpt_source_attribution": ["source_channel", "channel", "total_deals", "won_deals",
                               "open_deals", "stalled_deals", "won_value"],
    "rpt_forecast_detail": ["weighted_amount"],
    "rpt_deals_monthly": ["month", "pipeline", "deal_owner", "deals_created",
                          "total_amount", "open_deals", "open_amount", "won_deals",
                          "lost_deals", "won_value", "raw_forecast",
                          "weighted_forecast", "forecast_basis_deals",
                          "close_days_sum", "close_deals_n"],
    "rpt_funnel_monthly": ["month", "pipeline", "deal_owner", "stage_name",
                           "canonical_order", "is_open", "deal_count", "total_amount"],
    "dq_deal_flags": ["pipeline", "is_metric_grade"],
    "dq_check_results": ["run_id", "run_at", "status", "severity", "gate",
                         "fail_pct", "threshold_pct"],
    "rpt_deal_velocity": ["snapshot_date", "dealname", "pipeline", "deal_owner",
                          "velocity_category", "priority_score", "intervention_reason",
                          "days_since_last_activity", "amount", "is_whale", "is_zombie"],
    "rpt_pipeline_delta": ["pipeline", "stage_name", "deal_count_delta_7d",
                           "amount_delta_7d", "amount_delta_pct", "computed_at"],
    "rpt_weekly_calendar": ["week_start", "report_start", "report_end", "is_partial"],
    "rpt_weekly_stage_changes": ["week_start", "deal_id", "direction",
                                 "amount_at_change_usd", "current_amount_usd",
                                 "country", "geography_status", "reason_status",
                                 "is_bulk_change_week"],
    "rpt_weekly_deal_movement_summary": ["week_start", "deal_id", "country",
                                         "current_amount_usd", "stage_path_in_week",
                                         "stage_path_2026_through_today",
                                         "last_amount_at_change_usd",
                                         "current_value_rank_in_week"],
    "rpt_weekly_deal_activity": ["week_start", "deal_id", "association_status",
                                 "activities_logged", "meetings_booked",
                                 "meetings_scheduled", "meetings_completed"],
    "rpt_weekly_management_summary": ["week_start", "pipeline", "stage_changes",
                                      "activities_logged", "linkage_coverage_pct"],
    "rpt_weekly_country_summary": ["week_start", "pipeline", "country",
                                   "stage_changes", "activities_logged",
                                   "linkage_coverage_pct"],
    "rpt_activity_data_quality": ["created_at_coverage_pct", "deal_attribution_pct",
                                  "ambiguous_activities", "unlinked_activities",
                                  "meeting_outcome_coverage_pct"],
    "rpt_deal_weekly_review": ["country", "probability", "close_date",
                               "is_close_date_overdue", "data_completeness_pct"],
}


@pytest.fixture(scope="module")
def con():
    if not os.path.exists(data.DB_FILE):
        pytest.skip(f"live DB not found: {data.DB_FILE}")
    c = duckdb.connect(data.DB_FILE, read_only=True)
    yield c
    c.close()


@pytest.mark.parametrize("table_name,cols", CONTRACT.items())
def test_table_contract(con, table_name, cols):
    df = con.execute(f'SELECT * FROM "{table_name}" LIMIT 5').fetchdf()
    missing = [c for c in cols if c not in df.columns]
    assert not missing, f"{table_name} missing columns: {missing}"
    n = con.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
    assert n > 0, f"{table_name} is empty"


def test_money_formatting():
    assert charts.money(20_229_424) == "$20.2M"
    assert charts.money(11_257_360) == "$11.3M"
    assert charts.money(0) == "$0"
    assert charts.money(None) == "—"


def test_traffic_light():
    assert charts.traffic_light("pass") == "🟢"
    assert charts.traffic_light("fail") == "🔴"
    assert charts.traffic_light("broken") == "🟠"


def test_pipeline_label_round_trip():
    assert labels.pretty("pulse TH") == "Pulse (TH)"
    assert labels.pretty("Vantage PMF") == "Vantage (PMF)"
    for raw in labels.PIPELINE_DISPLAY:
        assert labels.to_raw(labels.pretty(raw)) == raw


def test_deals_base_contract(con):
    if not os.path.exists(data.DB_FILE):
        pytest.skip("live DB not found")
    df = data.deals_base()
    needed = {"id", "pipeline", "deal_owner", "stage_label", "stage_order",
              "create_date", "close_date", "amount", "prob",
              "is_open", "is_won", "is_lost"}
    assert needed <= set(df.columns), f"missing: {needed - set(df.columns)}"
    assert len(df) > 0
    # booleans usable for the clean-math KPIs
    assert df["is_open"].dtype == bool


def test_kpis_read_from_reporting_table():
    """kpis() reads rpt_deals_monthly — no metric is defined in Python. Summing the
    whole table reproduces the canonical all-time rpt_* numbers (the reporting layer
    is the single source of truth for the definitions)."""
    if not os.path.exists(data.DB_FILE):
        pytest.skip("live DB not found")
    m = data.table("rpt_deals_monthly")
    k = metrics.kpis(m)

    # kpis() must just sum/divide the table — recompute independently and match.
    won, lost = int(m["won_deals"].sum()), int(m["lost_deals"].sum())
    exp_win_rate = 100.0 * won / (won + lost) if (won + lost) else 0.0
    assert abs(k["win_rate"] - exp_win_rate) < 1e-6
    assert k["open_deals"] == int(m["open_deals"].sum())
    assert abs(k["pipeline_value"] - float(m["open_amount"].sum())) < 1e-6

    # cross-system consistency with the canonical tables built by the same run
    health = data.table("rpt_pipeline_health")
    fc = data.table("rpt_forecast_summary")
    assert k["open_deals"] == int(health["open_deals"].sum())
    assert abs(k["pipeline_value"] - float(health["pipeline_value"].sum())) < 1.0
    assert abs(k["won_value"] - float(health["won_value"].sum())) < 1.0
    assert abs(k["weighted_forecast"] - float(fc["probability_weighted_value"].sum())) < 1.0
    assert k["avg_days_to_close"] > 0

    # avg_days_to_close is pooled (Σdays / Σn) from rpt_deals_monthly; it must
    # match the deals-weighted average of rpt_pipeline_velocity.avg_days_to_close
    # (same won-deal population). Tolerance covers the per-pipeline ROUND(.,2).
    vel = data.table("rpt_pipeline_velocity")
    vel_pooled = float((vel["avg_days_to_close"] * vel["deals_measured"]).sum()
                       / vel["deals_measured"].sum())
    assert abs(k["avg_days_to_close"] - vel_pooled) < 0.1


def test_rep_win_rate_matches_owner_performance():
    """pages/4_Rep_Leaderboard win rate = won/total_deals per owner, summed from
    rpt_deals_monthly. It must equal the same ratio recomputed from the canonical
    rpt_owner_performance (won / total_deals) — no Python redefinition of the
    metric, only re-aggregation of additive columns."""
    if not os.path.exists(data.DB_FILE):
        pytest.skip("live DB not found")
    m = data.table("rpt_deals_monthly")
    m = m[m["deal_owner"].notna()]
    by_owner = m.groupby("deal_owner", as_index=False).agg(
        won=("won_deals", "sum"), total=("deals_created", "sum"))
    by_owner["win_rate"] = 100 * by_owner["won"] / by_owner["total"].replace(0, 1)

    op = data.table("rpt_owner_performance")
    op = op.groupby("owner_name", as_index=False).agg(
        won=("deals_won", "sum"), total=("total_deals", "sum"))
    op["win_rate"] = 100 * op["won"] / op["total"].replace(0, 1)

    joined = by_owner.set_index("deal_owner")["win_rate"].to_dict()
    ref = op.set_index("owner_name")["win_rate"].to_dict()
    shared = set(joined) & set(ref)
    assert shared, "no owners shared between rpt_deals_monthly and rpt_owner_performance"
    for owner in shared:
        assert abs(joined[owner] - ref[owner]) < 0.5, f"{owner}: {joined[owner]} vs {ref[owner]}"
