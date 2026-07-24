"""
analytics/pipeline.py — All analytical + reporting tables.
Merged from analytics_etl.py + reporting_etl.py.
Replaces DROP/CREATE with TRUNCATE + INSERT (live DDL in core/db.py + per-module inline CREATE TABLE IF NOT EXISTS; migrations/ is legacy Postgres, unused in DuckDB mode).

Stage classification (won/lost/open/stalled) comes from dim_stage, joined on
stage_id (the globally-unique PK). deals.pipeline is an unreliable/renamed label,
so the join is on stage_id ALONE — not (stage_id, pipeline). This replaces the
old `dealstage_name ILIKE '%won%'` matching, which both mis-grained conversion
math and disagreed with the taxonomy on ~65 deals. See audit/plan.md.
"""

from datetime import date
from core.db import execute_sql


def _run(label: str, table: str, sql: str):
    """Rebuild table from sql in DuckDB."""
    execute_sql(f"CREATE OR REPLACE TABLE {table} AS {sql}")
    rows = execute_sql(f"SELECT COUNT(*) FROM {table}", fetch=True)
    count = rows[0][0] if rows else 0
    print(f"  {label}: {count} rows")


# deals wrapped with canonical stage classification from dim_stage. Use this in
# place of `deals` wherever a query needs won/lost/open/stalled flags; the cls_*
# columns are NULL only when a stage_id is absent from dim_stage (guarded by the
# coverage test in tests/test_stages.py), and NULL is treated as false by FILTER.
DEALS_CLS = """
    SELECT
        d.*,
        s.is_won     AS cls_won,
        s.is_lost    AS cls_lost,
        s.is_open    AS cls_open,
        s.is_stalled AS cls_stalled,
        -- Typed, currency-quarantined money columns for AGGREGATION only.
        -- amount is a VARCHAR in raw HubSpot; TRY_CAST tolerates garbage (-> NULL
        -- instead of throwing the whole builder). Known non-USD deals (e.g. IDR)
        -- are nulled so they drop out of SUM/AVG rather than inflating a USD total
        -- with un-converted face value (one IDR deal = 98% of the old headline).
        -- NULL-currency deals are kept (HubSpot's account default is USD). There
        -- is no FX table yet, so non-USD value is quarantined, not converted.
        -- Per-row display rows keep raw d.amount + d.deal_currency. See
        -- logic/foundations.md §8.
        CASE WHEN d.deal_currency IS NULL OR UPPER(TRIM(d.deal_currency)) = 'USD'
             THEN TRY_CAST(d.amount AS DOUBLE) END                AS amount_usd,
        CASE WHEN d.deal_currency IS NULL OR UPPER(TRIM(d.deal_currency)) = 'USD'
             THEN TRY_CAST(d.hs_forecast_amount AS DOUBLE) END    AS hs_forecast_amount_usd
    FROM deals d
    LEFT JOIN dim_stage s ON d.dealstage = s.stage_id
"""


# Canonical semantic activity layer used by every activity mart. CRM creation
# time measures logging/productivity; event_at measures when the work happened.
# Only completed calls, sent/incoming emails, and completed meetings count as
# documented customer touches. Notes/tasks remain visible as CRM execution but
# do not make a deal look customer-engaged.
ACTIVITY_FACT = """
    SELECT
        a.*,
        CASE WHEN ad.activity_id IS NOT NULL THEN ad.deal_id ELSE a.deal_id END
            AS attributed_deal_id,
        COALESCE(
            ad.attribution_method,
            CASE WHEN a.deal_id IS NOT NULL THEN 'DIRECT' ELSE 'UNLINKED' END
        ) AS attribution_method,
        CASE
            WHEN a.activity_type = 'meetings' THEN a.meeting_start
            ELSE a.hs_timestamp
        END AS event_at,
        CASE
            WHEN a.activity_type = 'calls' AND UPPER(COALESCE(a.status, '')) = 'COMPLETED'
                THEN TRUE
            WHEN a.activity_type = 'emails' AND (
                UPPER(COALESCE(a.status, '')) = 'SENT'
                OR UPPER(COALESCE(a.direction, '')) = 'INCOMING_EMAIL'
            ) THEN TRUE
            WHEN a.activity_type = 'meetings'
                 AND UPPER(COALESCE(a.outcome, '')) = 'COMPLETED' THEN TRUE
            ELSE FALSE
        END AS is_customer_touch
    FROM activities a
    LEFT JOIN activity_deal_attribution ad
      ON ad.activity_type = a.activity_type AND ad.activity_id = a.id
    WHERE NOT COALESCE(a.archived, FALSE)
"""


# ── Reporting tables ──────────────────────────────────────────────────────────


def build_pipeline_velocity():
    """Aggregate time-to-close stats per pipeline (won deals only)."""
    _run(
        "rpt_pipeline_velocity",
        "rpt_pipeline_velocity",
        f"""
        SELECT
            pipeline,
            COUNT(*) AS deals_measured,
            ROUND(AVG(EXTRACT(EPOCH FROM (closedate::TIMESTAMP - createdate::TIMESTAMP)) / 86400)::NUMERIC, 2)
                AS avg_days_to_close,
            ROUND(quantile_cont(
                EXTRACT(EPOCH FROM (closedate::TIMESTAMP - createdate::TIMESTAMP)) / 86400, 0.5
            )::NUMERIC, 2) AS median_close_time,
            ROUND(MIN(EXTRACT(EPOCH FROM (closedate::TIMESTAMP - createdate::TIMESTAMP)) / 86400)::NUMERIC, 0)::INTEGER
                AS min_days_to_close,
            ROUND(MAX(EXTRACT(EPOCH FROM (closedate::TIMESTAMP - createdate::TIMESTAMP)) / 86400)::NUMERIC, 0)::INTEGER
                AS max_days_to_close,
            NOW() AS created_at
        FROM ({DEALS_CLS}) deals
        WHERE closedate IS NOT NULL
          AND createdate IS NOT NULL
          AND cls_won
        GROUP BY pipeline
        ORDER BY avg_days_to_close
    """,
    )


def build_owner_performance():
    _run(
        "rpt_owner_performance",
        "rpt_owner_performance",
        f"""
        SELECT
            COALESCE(d.deal_owner, '__unassigned__')          AS owner_id,
            COALESCE(o.name, d.deal_owner, 'Unassigned')      AS owner_name,
            d.pipeline,
            COUNT(*) AS total_deals,
            COUNT(*) FILTER (WHERE cls_won)  AS deals_won,
            COUNT(*) FILTER (WHERE cls_lost) AS deals_lost,
            ROUND(100.0 * COUNT(*) FILTER (WHERE cls_won) /
                NULLIF(COUNT(*), 0), 2) AS win_rate,
            SUM(d.amount_usd) AS total_pipeline_value,
            SUM(d.amount_usd) FILTER (WHERE cls_won)  AS won_value,
            SUM(d.amount_usd) FILTER (WHERE cls_lost) AS lost_value,
            ROUND(AVG(d.amount_usd)::NUMERIC, 2) AS avg_deal_size,
            NOW() AS created_at
        FROM ({DEALS_CLS}) d
        LEFT JOIN dim_owners o ON COALESCE(d.deal_owner, '__unassigned__') = o.owner_id
        GROUP BY 1, 2, d.pipeline
        ORDER BY total_pipeline_value DESC NULLS LAST
    """,
    )


def build_deals_snapshot():
    """Append today's snapshot row (idempotent — deletes today's rows first)."""
    today = date.today().isoformat()
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_deals_snapshot (
            snapshot_date DATE,
            pipeline      VARCHAR,
            stage_name    VARCHAR,
            deal_count    INTEGER,
            total_amount  DOUBLE,
            new_deals     INTEGER,
            won_deals     INTEGER,
            lost_deals    INTEGER,
            created_at    TIMESTAMP
        )
        """
    )
    execute_sql(f"DELETE FROM rpt_deals_snapshot WHERE snapshot_date = '{today}'")
    execute_sql(f"""
        INSERT INTO rpt_deals_snapshot
        SELECT
            '{today}'::DATE AS snapshot_date,
            pipeline,
            dealstage_name AS stage_name,
            COUNT(*) AS deal_count,
            SUM(amount_usd) AS total_amount,
            COUNT(*) FILTER (WHERE dealstage_name = 'Meeting Setup') AS new_deals,
            COUNT(*) FILTER (WHERE cls_won)  AS won_deals,
            COUNT(*) FILTER (WHERE cls_lost) AS lost_deals,
            NOW() AS created_at
        FROM ({DEALS_CLS}) deals
        WHERE pipeline IS NOT NULL
        GROUP BY pipeline, dealstage_name
    """)
    rows = execute_sql(
        f"SELECT COUNT(*) FROM rpt_deals_snapshot WHERE snapshot_date = '{today}'",
        fetch=True,
    )
    print(
        f"  rpt_deals_snapshot: {rows[0][0] if rows else 0} rows appended for {today}"
    )


# ── Date-grained reporting facts (back the Streamlit create-date filter) ──────
# Grain is the deal's CREATED month so a create-date range filter maps to a
# contiguous set of month rows. Every measure is stored as an additive
# numerator/denominator (counts, sums) — never a pre-divided ratio — so the
# dashboard can sum across the filtered window and derive ratios itself. The
# metric *definitions* (what counts as won/open, the 0.5-default weighted
# forecast) live here, mirroring the all-time rpt_* tables; summing all months
# for a pipeline reproduces those all-time numbers.


def build_deals_monthly():
    """Per-(created month, pipeline, owner) KPI fact. Mirrors the definitions in
    rpt_pipeline_health (pooled win rate), rpt_forecast_summary (0.5-default
    weighted forecast) and rpt_pipeline_velocity (avg days to close), but stored
    additively so the dashboard can re-aggregate over an arbitrary month range."""
    _run(
        "rpt_deals_monthly",
        "rpt_deals_monthly",
        f"""
        SELECT
            strftime(createdate::TIMESTAMP, '%Y-%m') AS month,
            pipeline,
            deal_owner,
            COUNT(*) AS deals_created,
            SUM(amount_usd) AS total_amount,
            COUNT(*) FILTER (WHERE cls_open) AS open_deals,
            SUM(amount_usd) FILTER (WHERE cls_open) AS open_amount,
            COUNT(*) FILTER (WHERE cls_won)  AS won_deals,
            COUNT(*) FILTER (WHERE cls_lost) AS lost_deals,
            SUM(amount_usd) FILTER (WHERE cls_won)  AS won_value,
            SUM(amount_usd) FILTER (WHERE cls_lost) AS lost_value,
            -- raw_forecast pairs with weighted_forecast: same open population as
            -- rpt_forecast_summary.raw_pipeline_value (NOT won AND NOT lost),
            -- distinct from open_amount above (which mirrors pipeline_health's cls_open).
            ROUND(SUM(amount_usd) FILTER (
                WHERE (cls_open OR cls_stalled)
            )::NUMERIC, 2) AS raw_forecast,
            -- weighted_forecast mirrors rpt_forecast_summary (progression.py):
            -- population is (cls_open OR cls_stalled); value is amount × probability
            -- (default 0.5 when probability won't cast — currently dead code: prob
            -- is 100% populated on a 0–100 scale). We do NOT use hs_forecast_amount:
            -- in this HubSpot export it equals the raw amount (unweighted), so
            -- preferring it silently disabled the probability weighting (~4.5x
            -- overstatement). All money is the currency-quarantined *_usd column.
            ROUND(SUM(CASE
                WHEN (cls_open OR cls_stalled)
                THEN amount_usd * COALESCE(TRY_CAST(probability AS DOUBLE) / 100.0, 0.5)
                ELSE 0
            END)::NUMERIC, 2) AS weighted_forecast,
            -- deal count of the forecast population (NOT won AND NOT lost) — pairs
            -- with raw_forecast/weighted_forecast. Distinct from open_deals, which
            -- uses cls_open (excludes stalled/unclassified non-terminal deals).
            COUNT(*) FILTER (WHERE (cls_open OR cls_stalled)) AS forecast_basis_deals,
            SUM(EXTRACT(EPOCH FROM (closedate::TIMESTAMP - createdate::TIMESTAMP)) / 86400)
                FILTER (WHERE cls_won AND closedate IS NOT NULL) AS close_days_sum,
            COUNT(*) FILTER (WHERE cls_won AND closedate IS NOT NULL) AS close_deals_n,
            NOW() AS computed_at
        FROM ({DEALS_CLS}) deals
        WHERE createdate IS NOT NULL
        GROUP BY 1, 2, 3
        ORDER BY month DESC, pipeline
    """,
    )


def build_funnel_monthly():
    """Per-(created month, pipeline, owner, stage) funnel fact. Backs the
    'open deals by stage' charts. is_open / canonical_order come from dim_stage
    (join on stage_id alone); the dashboard filters is_open and orders by
    canonical_order. Separate from rpt_funnel_weekly, which keeps its cumulative
    weekly-snapshot semantics for the static HTML dashboard."""
    _run(
        "rpt_funnel_monthly",
        "rpt_funnel_monthly",
        """
        SELECT
            strftime(d.createdate::TIMESTAMP, '%Y-%m') AS month,
            d.pipeline,
            d.deal_owner,
            COALESCE(s.stage_name, d.dealstage_name) AS stage_name,
            s.canonical_order,
            COALESCE(s.is_open, FALSE) AS is_open,
            COUNT(*) AS deal_count,
            -- currency-quarantined money (mirrors DEALS_CLS.amount_usd; this query
            -- joins deals directly for stage_name/canonical_order, so inline it).
            SUM(CASE WHEN d.deal_currency IS NULL OR UPPER(TRIM(d.deal_currency)) = 'USD'
                     THEN TRY_CAST(d.amount AS DOUBLE) END) AS total_amount,
            NOW() AS computed_at
        FROM deals d
        LEFT JOIN dim_stage s ON d.dealstage = s.stage_id
        WHERE d.createdate IS NOT NULL
        GROUP BY 1, 2, 3, 4, 5, 6
        ORDER BY month DESC, d.pipeline, canonical_order
    """,
    )


# ── Analytics tables ──────────────────────────────────────────────────────────


def build_deal_activity_metrics():
    """One row per deal with comparable 2026 execution and true-touch metrics."""
    _run(
        "rpt_deal_activity_metrics",
        "rpt_deal_activity_metrics",
        f"""
        WITH deals_classified AS ({DEALS_CLS}),
        activity_fact AS ({ACTIVITY_FACT}),
        eligible AS (
            SELECT
                d.id AS deal_id,
                af.*,
                af.activity_created_at >= TIMESTAMP '2026-01-01 00:00:00'
                    AND af.activity_created_at <= CURRENT_TIMESTAMP
                    AND (
                        NOT (COALESCE(d.cls_won, FALSE) OR COALESCE(d.cls_lost, FALSE))
                        OR d.closedate IS NULL
                        OR af.activity_created_at::DATE <= d.closedate::DATE
                    ) AS is_execution_record,
                af.event_at >= TIMESTAMP '2026-01-01 00:00:00'
                    AND af.event_at <= CURRENT_TIMESTAMP
                    AND (
                        NOT (COALESCE(d.cls_won, FALSE) OR COALESCE(d.cls_lost, FALSE))
                        OR d.closedate IS NULL
                        OR af.event_at::DATE <= d.closedate::DATE
                    ) AS is_event_record
            FROM deals_classified d
            JOIN activity_fact af ON af.attributed_deal_id = d.id
        ),
        rollup AS (
            SELECT
                deal_id,
                COUNT(*) FILTER (WHERE is_execution_record) AS activity_records_logged,
                COUNT(*) FILTER (
                    WHERE is_execution_record
                      AND activity_created_at >= CURRENT_TIMESTAMP - INTERVAL '7 days'
                ) AS activity_records_7d,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND attribution_method = 'DIRECT'
                ) AS direct_activity_records,
                COUNT(*) FILTER (
                    WHERE is_execution_record
                      AND attribution_method IN ('COMPANY_SINGLE', 'CONTACT_COMPANY_SINGLE')
                ) AS inferred_activity_records,
                COUNT(*) FILTER (
                    WHERE is_event_record AND is_customer_touch
                ) AS customer_touches,
                COUNT(*) FILTER (
                    WHERE is_customer_touch
                      AND event_at BETWEEN CURRENT_TIMESTAMP - INTERVAL '30 days'
                                       AND CURRENT_TIMESTAMP
                ) AS customer_touches_30d,
                COUNT(*) FILTER (
                    WHERE is_event_record AND activity_type = 'calls'
                ) AS call_attempts,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'calls'
                      AND activity_created_at >= CURRENT_TIMESTAMP - INTERVAL '7 days'
                ) AS calls_logged_7d,
                COUNT(*) FILTER (
                    WHERE is_event_record AND activity_type = 'calls'
                      AND UPPER(COALESCE(status, '')) = 'COMPLETED'
                ) AS completed_calls,
                COUNT(*) FILTER (
                    WHERE is_event_record AND activity_type = 'emails'
                      AND UPPER(COALESCE(status, '')) = 'SENT'
                ) AS sent_emails,
                COUNT(*) FILTER (
                    WHERE is_event_record AND activity_type = 'emails'
                      AND UPPER(COALESCE(direction, '')) = 'INCOMING_EMAIL'
                ) AS incoming_emails,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'emails'
                      AND activity_created_at >= CURRENT_TIMESTAMP - INTERVAL '7 days'
                ) AS emails_logged_7d,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'notes'
                ) AS notes_logged,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'notes'
                      AND activity_created_at >= CURRENT_TIMESTAMP - INTERVAL '7 days'
                ) AS notes_logged_7d,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'tasks'
                ) AS tasks_created,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'tasks'
                      AND UPPER(COALESCE(status, '')) = 'COMPLETED'
                ) AS tasks_completed,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'meetings'
                ) AS meetings_booked,
                COUNT(*) FILTER (
                    WHERE is_execution_record AND activity_type = 'meetings'
                      AND activity_created_at >= CURRENT_TIMESTAMP - INTERVAL '7 days'
                ) AS meetings_booked_7d,
                COUNT(*) FILTER (
                    WHERE is_event_record AND activity_type = 'meetings'
                      AND UPPER(COALESCE(outcome, '')) NOT IN ('CANCELED', 'RESCHEDULED')
                ) AS meetings_scheduled,
                COUNT(*) FILTER (
                    WHERE is_event_record AND activity_type = 'meetings'
                      AND UPPER(COALESCE(outcome, '')) = 'COMPLETED'
                ) AS meetings_completed,
                MAX(event_at) FILTER (
                    WHERE is_event_record AND is_customer_touch
                ) AS last_customer_touch_at,
                MIN(event_at) FILTER (
                    WHERE is_event_record AND is_customer_touch
                ) AS first_customer_touch_at,
                ARG_MAX(activity_type, event_at) FILTER (
                    WHERE is_event_record AND is_customer_touch
                ) AS last_customer_touch_type,
                MAX(activity_created_at) FILTER (WHERE is_execution_record)
                    AS last_activity_logged_at
            FROM eligible
            GROUP BY deal_id
        )
        SELECT
            d.id AS deal_id,
            d.dealname,
            d.pipeline,
            d.dealstage_name AS current_stage,
            d.deal_owner,
            g.country_raw,
            COALESCE(g.country, 'Unknown') AS country,
            COALESCE(g.geography_basis, 'Unavailable') AS geography_basis,
            COALESCE(g.geography_status, 'No geography record') AS geography_status,
            CASE
                WHEN d.cls_won THEN 'Won'
                WHEN d.cls_lost THEN 'Lost'
                WHEN d.cls_stalled THEN 'Stalled'
                ELSE 'Open'
            END AS deal_outcome,
            d.amount_usd,
            d.createdate::DATE AS deal_created_date,
            d.closedate::DATE AS close_date,
            CASE WHEN d.closedate IS NOT NULL AND d.createdate IS NOT NULL
                 THEN (d.closedate::DATE - d.createdate::DATE)::INTEGER END
                AS days_to_close,
            CASE
                WHEN d.cls_won OR d.cls_lost THEN
                    d.closedate::DATE BETWEEN DATE '2026-01-01' AND CURRENT_DATE
                ELSE TRUE
            END AS is_2026_comparison_cohort,
            COALESCE(r.activity_records_logged, 0) AS activity_records_logged,
            COALESCE(r.activity_records_7d, 0) AS activity_records_7d,
            COALESCE(r.direct_activity_records, 0) AS direct_activity_records,
            COALESCE(r.inferred_activity_records, 0) AS inferred_activity_records,
            COALESCE(r.customer_touches, 0) AS customer_touches,
            COALESCE(r.customer_touches_30d, 0) AS customer_touches_30d,
            COALESCE(r.call_attempts, 0) AS call_attempts,
            COALESCE(r.calls_logged_7d, 0) AS calls_logged_7d,
            COALESCE(r.completed_calls, 0) AS completed_calls,
            COALESCE(r.sent_emails, 0) AS sent_emails,
            COALESCE(r.incoming_emails, 0) AS incoming_emails,
            COALESCE(r.emails_logged_7d, 0) AS emails_logged_7d,
            COALESCE(r.notes_logged, 0) AS notes_logged,
            COALESCE(r.notes_logged_7d, 0) AS notes_logged_7d,
            COALESCE(r.tasks_created, 0) AS tasks_created,
            COALESCE(r.tasks_completed, 0) AS tasks_completed,
            COALESCE(r.meetings_booked, 0) AS meetings_booked,
            COALESCE(r.meetings_booked_7d, 0) AS meetings_booked_7d,
            COALESCE(r.meetings_scheduled, 0) AS meetings_scheduled,
            COALESCE(r.meetings_completed, 0) AS meetings_completed,
            r.last_customer_touch_at,
            r.first_customer_touch_at,
            r.last_customer_touch_type,
            r.last_activity_logged_at,
            CASE WHEN r.last_customer_touch_at IS NOT NULL
                 THEN (CURRENT_DATE - r.last_customer_touch_at::DATE)::INTEGER END
                AS days_since_customer_touch,
            CASE
                WHEN r.last_customer_touch_at IS NULL THEN 'NO DOCUMENTED TOUCH'
                WHEN CURRENT_DATE - r.last_customer_touch_at::DATE > 14 THEN 'GOING COLD'
                WHEN CURRENT_DATE - r.last_customer_touch_at::DATE > 7 THEN 'WARM'
                ELSE 'ACTIVE'
            END AS engagement_health,
            NOW() AS computed_at
        FROM deals_classified d
        LEFT JOIN rollup r ON r.deal_id = d.id
        LEFT JOIN dim_deal_geography g ON g.deal_id = d.id
        WHERE d.pipeline IS NOT NULL
    """,
    )


def build_activity_by_stage():
    """Attribute activity to the historical deal stage active at event time."""
    _run(
        "rpt_activity_by_stage",
        "rpt_activity_by_stage",
        f"""
        WITH activity_fact AS ({ACTIVITY_FACT}),
        event_rows AS (
            SELECT
                af.*,
                COALESCE(h.pipeline, d.pipeline, 'Unknown') AS pipeline_at_event,
                COALESCE(h.to_stage_name, 'Unknown at event time') AS stage_at_event,
                CASE WHEN h.deal_id IS NULL THEN 'Unmatched' ELSE 'Matched' END
                    AS stage_match_status
            FROM activity_fact af
            LEFT JOIN deals d ON d.id = af.attributed_deal_id
            LEFT JOIN LATERAL (
                SELECT pipeline, to_stage_name, deal_id
                FROM deal_stage_history h
                WHERE h.deal_id = af.attributed_deal_id
                  AND h.entered_at <= af.event_at
                  AND (h.exited_at IS NULL OR af.event_at < h.exited_at)
                ORDER BY h.entered_at DESC
                LIMIT 1
            ) h ON TRUE
            WHERE af.attributed_deal_id IS NOT NULL
              AND af.event_at >= TIMESTAMP '2026-01-01 00:00:00'
              AND af.event_at <= CURRENT_TIMESTAMP
        ),
        stage_population AS (
            SELECT pipeline, to_stage_name,
                   COUNT(DISTINCT deal_id) AS deals_entered_stage
            FROM deal_stage_history
            WHERE entered_at <= CURRENT_TIMESTAMP
              AND (exited_at IS NULL OR exited_at >= TIMESTAMP '2026-01-01 00:00:00')
            GROUP BY pipeline, to_stage_name
        )
        SELECT
            e.pipeline_at_event AS pipeline,
            e.stage_at_event AS dealstage_name,
            e.stage_match_status,
            COALESCE(MAX(p.deals_entered_stage), 0) AS deals_entered_stage,
            COUNT(DISTINCT e.attributed_deal_id) AS deals_touched,
            ROUND(100.0 * COUNT(DISTINCT e.attributed_deal_id)
                  / NULLIF(MAX(p.deals_entered_stage), 0), 1) AS touch_rate_pct,
            COUNT(*) AS activity_events,
            ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT e.attributed_deal_id), 0), 2)
                AS activities_per_touched_deal,
            COUNT(*) FILTER (WHERE e.is_customer_touch) AS customer_touches,
            COUNT(*) FILTER (WHERE e.activity_type = 'calls') AS call_attempts,
            COUNT(*) FILTER (
                WHERE e.activity_type = 'calls'
                  AND UPPER(COALESCE(e.status, '')) = 'COMPLETED'
            ) AS completed_calls,
            COUNT(*) FILTER (
                WHERE e.activity_type = 'emails'
                  AND UPPER(COALESCE(e.status, '')) = 'SENT'
            ) AS sent_emails,
            COUNT(*) FILTER (
                WHERE e.activity_type = 'emails'
                  AND UPPER(COALESCE(e.direction, '')) = 'INCOMING_EMAIL'
            ) AS incoming_emails,
            COUNT(*) FILTER (WHERE e.activity_type = 'notes') AS notes_logged,
            COUNT(*) FILTER (
                WHERE e.activity_type = 'tasks'
                  AND UPPER(COALESCE(e.status, '')) = 'COMPLETED'
            ) AS completed_tasks,
            COUNT(*) FILTER (
                WHERE e.activity_type = 'meetings'
                  AND UPPER(COALESCE(e.outcome, '')) NOT IN ('CANCELED', 'RESCHEDULED')
            ) AS meetings_scheduled,
            COUNT(*) FILTER (
                WHERE e.activity_type = 'meetings'
                  AND UPPER(COALESCE(e.outcome, '')) = 'COMPLETED'
            ) AS meetings_completed,
            COUNT(*) FILTER (WHERE e.attribution_method = 'DIRECT') AS direct_events,
            COUNT(*) FILTER (
                WHERE e.attribution_method IN ('COMPANY_SINGLE', 'CONTACT_COMPANY_SINGLE')
            ) AS inferred_events,
            NOW() AS computed_at
        FROM event_rows e
        LEFT JOIN stage_population p
          ON p.pipeline = e.pipeline_at_event AND p.to_stage_name = e.stage_at_event
        GROUP BY e.pipeline_at_event, e.stage_at_event, e.stage_match_status
        ORDER BY activity_events DESC
    """,
    )


def build_win_loss_activities():
    _run(
        "rpt_win_loss_activities",
        "rpt_win_loss_activities",
        """
        SELECT
            pipeline,
            deal_outcome,
            CASE WHEN deal_outcome IN ('Won', 'Lost')
                 THEN 'Closed in 2026; activity on/before close date'
                 ELSE 'Current open/stalled; 2026 activity through today' END
                AS cohort_definition,
            COUNT(*) AS num_deals,
            COUNT(*) FILTER (WHERE activity_records_logged > 0) AS deals_with_activity,
            COUNT(*) FILTER (WHERE customer_touches > 0) AS deals_with_customer_touch,
            ROUND(100.0 * COUNT(*) FILTER (WHERE customer_touches > 0)
                  / NULLIF(COUNT(*), 0), 1) AS customer_touch_coverage_pct,
            SUM(amount_usd) AS total_value,
            ROUND(AVG(amount_usd), 2) AS avg_deal_size,
            SUM(activity_records_logged) AS activity_records_logged,
            ROUND(AVG(activity_records_logged), 2) AS avg_activity_records_per_deal,
            ROUND(MEDIAN(activity_records_logged), 2) AS median_activity_records_per_deal,
            SUM(customer_touches) AS customer_touches,
            ROUND(AVG(customer_touches), 2) AS avg_customer_touches_per_deal,
            SUM(call_attempts) AS call_attempts,
            SUM(completed_calls) AS completed_calls,
            SUM(sent_emails) AS sent_emails,
            SUM(incoming_emails) AS incoming_emails,
            SUM(meetings_booked) AS meetings_booked,
            SUM(meetings_completed) AS meetings_completed,
            SUM(notes_logged) AS notes_logged,
            SUM(tasks_completed) AS tasks_completed,
            ROUND(AVG(days_to_close), 1) AS avg_days_to_close,
            NOW() AS computed_at
        FROM rpt_deal_activity_metrics
        WHERE is_2026_comparison_cohort
        GROUP BY pipeline, deal_outcome
        ORDER BY pipeline, deal_outcome
    """,
    )


def build_pipeline_health():
    """Pipeline KPIs. pipeline_value is OPEN pipeline only (deals still in play);
    won/lost are reported separately. The old version summed amount over every
    deal ever (won+lost+open), so the headline "pipeline" was really lifetime
    deal volume. all_deals_value preserves that legacy total for reference."""
    _run(
        "rpt_pipeline_health",
        "rpt_pipeline_health",
        f"""
        SELECT
            pipeline,
            COUNT(*) AS total_deals,
            SUM(amount_usd) FILTER (WHERE cls_open) AS pipeline_value,
            SUM(amount_usd) AS all_deals_value,
            ROUND(AVG(amount_usd)::NUMERIC, 2) AS avg_deal_size,
            SUM(amount_usd) FILTER (WHERE cls_won)  AS won_value,
            SUM(amount_usd) FILTER (WHERE cls_lost) AS lost_value,
            COUNT(*) FILTER (WHERE cls_won OR cls_lost) AS closed_deals,
            COUNT(*) FILTER (WHERE cls_open) AS open_deals,
            ROUND(
                COUNT(*) FILTER (WHERE cls_won) * 100.0 /
                NULLIF(COUNT(*) FILTER (WHERE cls_won OR cls_lost), 0),
            2) AS win_rate_pct
        FROM ({DEALS_CLS}) deals
        GROUP BY pipeline
    """,
    )


def build_activity_summary():
    """Week × activity type: what was logged versus what actually happened?"""
    _run(
        "rpt_activity_summary",
        "rpt_activity_summary",
        f"""
        WITH activity_fact AS ({ACTIVITY_FACT}),
        weeks AS (
            SELECT gs::DATE AS week_start
            FROM generate_series(
                DATE '2025-12-29', DATE_TRUNC('week', CURRENT_DATE)::DATE,
                INTERVAL '7 days'
            ) t(gs)
        ),
        types(activity_type) AS (
            VALUES ('calls'), ('emails'), ('meetings'), ('notes'), ('tasks')
        ),
        logged AS (
            SELECT
                DATE_TRUNC('week', activity_created_at)::DATE AS week_start,
                activity_type,
                COUNT(*) AS records_created,
                COUNT(*) FILTER (WHERE attributed_deal_id IS NOT NULL)
                    AS attributed_records,
                COUNT(*) FILTER (WHERE attribution_method = 'DIRECT') AS direct_records,
                COUNT(*) FILTER (
                    WHERE attribution_method IN ('COMPANY_SINGLE', 'CONTACT_COMPANY_SINGLE')
                ) AS inferred_records,
                COUNT(*) FILTER (WHERE attribution_method LIKE 'AMBIGUOUS%')
                    AS ambiguous_records,
                COUNT(*) FILTER (WHERE attribution_method = 'UNLINKED')
                    AS unlinked_records,
                COUNT(DISTINCT attributed_deal_id) AS deals_touched,
                COUNT(DISTINCT hubspot_owner_id) AS owners_active,
                COUNT(*) FILTER (
                    WHERE activity_type = 'meetings'
                ) AS meetings_booked,
                COUNT(*) FILTER (
                    WHERE activity_type = 'tasks'
                      AND UPPER(COALESCE(status, '')) = 'COMPLETED'
                ) AS completed_tasks_logged
            FROM activity_fact
            WHERE activity_created_at >= TIMESTAMP '2026-01-01 00:00:00'
              AND activity_created_at <= CURRENT_TIMESTAMP
            GROUP BY week_start, activity_type
        ),
        occurred AS (
            SELECT
                DATE_TRUNC('week', event_at)::DATE AS week_start,
                activity_type,
                COUNT(*) AS event_records,
                COUNT(*) FILTER (WHERE is_customer_touch) AS customer_touches,
                COUNT(*) FILTER (
                    WHERE activity_type = 'calls'
                ) AS call_attempts,
                COUNT(*) FILTER (
                    WHERE activity_type = 'calls'
                      AND UPPER(COALESCE(status, '')) = 'COMPLETED'
                ) AS completed_calls,
                COUNT(*) FILTER (
                    WHERE activity_type = 'emails'
                      AND UPPER(COALESCE(status, '')) = 'SENT'
                ) AS sent_emails,
                COUNT(*) FILTER (
                    WHERE activity_type = 'emails'
                      AND UPPER(COALESCE(direction, '')) = 'INCOMING_EMAIL'
                ) AS incoming_emails,
                COUNT(*) FILTER (
                    WHERE activity_type = 'meetings'
                      AND UPPER(COALESCE(outcome, '')) NOT IN ('CANCELED', 'RESCHEDULED')
                ) AS meetings_scheduled,
                COUNT(*) FILTER (
                    WHERE activity_type = 'meetings'
                      AND UPPER(COALESCE(outcome, '')) = 'COMPLETED'
                ) AS meetings_completed
            FROM activity_fact
            WHERE event_at >= TIMESTAMP '2026-01-01 00:00:00'
              AND event_at <= CURRENT_TIMESTAMP
            GROUP BY week_start, activity_type
        )
        SELECT
            w.week_start,
            w.week_start + 6 AS week_end,
            t.activity_type,
            COALESCE(l.records_created, 0) AS records_created,
            COALESCE(l.attributed_records, 0) AS attributed_records,
            COALESCE(ROUND(100.0 * l.attributed_records
                / NULLIF(l.records_created, 0), 1), 0) AS deal_attribution_pct,
            COALESCE(l.direct_records, 0) AS direct_records,
            COALESCE(l.inferred_records, 0) AS inferred_records,
            COALESCE(l.ambiguous_records, 0) AS ambiguous_records,
            COALESCE(l.unlinked_records, 0) AS unlinked_records,
            COALESCE(l.deals_touched, 0) AS deals_touched,
            COALESCE(l.owners_active, 0) AS owners_active,
            COALESCE(o.event_records, 0) AS event_records,
            COALESCE(o.customer_touches, 0) AS customer_touches,
            COALESCE(o.call_attempts, 0) AS call_attempts,
            COALESCE(o.completed_calls, 0) AS completed_calls,
            COALESCE(o.sent_emails, 0) AS sent_emails,
            COALESCE(o.incoming_emails, 0) AS incoming_emails,
            COALESCE(l.meetings_booked, 0) AS meetings_booked,
            COALESCE(o.meetings_scheduled, 0) AS meetings_scheduled,
            COALESCE(o.meetings_completed, 0) AS meetings_completed,
            COALESCE(l.completed_tasks_logged, 0) AS completed_tasks_logged,
            NOW() AS computed_at
        FROM weeks w CROSS JOIN types t
        LEFT JOIN logged l USING (week_start, activity_type)
        LEFT JOIN occurred o USING (week_start, activity_type)
        ORDER BY w.week_start, t.activity_type
    """,
    )


def build_engagement_correlation():
    """Closed-deal win rate by documented customer-touch band."""
    _run(
        "rpt_engagement_correlation",
        "rpt_engagement_correlation",
        """
        WITH closed AS (
            SELECT *,
                CASE
                    WHEN customer_touches = 0 THEN '0'
                    WHEN customer_touches <= 2 THEN '1-2'
                    WHEN customer_touches <= 5 THEN '3-5'
                    WHEN customer_touches <= 10 THEN '6-10'
                    ELSE '11+'
                END AS customer_touch_band,
                CASE
                    WHEN customer_touches = 0 THEN 0
                    WHEN customer_touches <= 2 THEN 1
                    WHEN customer_touches <= 5 THEN 2
                    WHEN customer_touches <= 10 THEN 3
                    ELSE 4
                END AS band_order
            FROM rpt_deal_activity_metrics
            WHERE deal_outcome IN ('Won', 'Lost') AND is_2026_comparison_cohort
        ),
        grouped AS (
            SELECT pipeline, customer_touch_band, band_order,
                   COUNT(*) AS closed_deals,
                   COUNT(*) FILTER (WHERE deal_outcome = 'Won') AS won_deals,
                   COUNT(*) FILTER (WHERE deal_outcome = 'Lost') AS lost_deals,
                   AVG(customer_touches) AS avg_customer_touches,
                   MEDIAN(customer_touches) AS median_customer_touches,
                   AVG(activity_records_logged) AS avg_activity_records,
                   AVG(amount_usd) AS avg_deal_value,
                   AVG(days_to_close) AS avg_days_to_close
            FROM closed GROUP BY pipeline, customer_touch_band, band_order
            UNION ALL
            SELECT 'All pipelines', customer_touch_band, band_order,
                   COUNT(*),
                   COUNT(*) FILTER (WHERE deal_outcome = 'Won'),
                   COUNT(*) FILTER (WHERE deal_outcome = 'Lost'),
                   AVG(customer_touches), MEDIAN(customer_touches),
                   AVG(activity_records_logged), AVG(amount_usd), AVG(days_to_close)
            FROM closed GROUP BY customer_touch_band, band_order
        )
        SELECT
            pipeline, customer_touch_band, band_order,
            closed_deals, won_deals, lost_deals,
            ROUND(100.0 * won_deals / NULLIF(closed_deals, 0), 1)
                AS win_rate_closed_pct,
            ROUND(avg_customer_touches, 2) AS avg_customer_touches,
            ROUND(median_customer_touches, 2) AS median_customer_touches,
            ROUND(avg_activity_records, 2) AS avg_activity_records,
            ROUND(avg_deal_value, 2) AS avg_deal_value,
            ROUND(avg_days_to_close, 1) AS avg_days_to_close,
            closed_deals < 5 AS is_small_sample,
            NOW() AS computed_at
        FROM grouped
        ORDER BY pipeline, band_order
    """,
    )


def run_etl():
    print("\n=== Pipeline Analytics ETL ===")
    print("\n[Reporting tables]")
    build_pipeline_velocity()
    build_owner_performance()
    build_deals_snapshot()
    build_deals_monthly()
    build_funnel_monthly()

    print("\n[Analytics tables]")
    build_deal_activity_metrics()
    build_activity_by_stage()
    build_win_loss_activities()
    build_pipeline_health()
    build_activity_summary()
    build_engagement_correlation()

    print("Pipeline Analytics ETL complete")


if __name__ == "__main__":
    run_etl()
