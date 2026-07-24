"""
analytics/velocity.py — Deal velocity scoring + benchmarks.

Two jobs:
  refresh_benchmarks() — rebuild benchmark tables in DuckDB
  build_velocity_scores() — Compute and INSERT today's rpt_deal_velocity rows

Velocity categories (priority order):
  REGRESSED     — last transition was backward in stage order
  STALLED       — ratio > 2.0, or stalled-type stage, or no activity 15d+
  SLOWING       — ratio 1.2–2.0, or no activity 8–14d
  ON_TRACK      — ratio 0.5–1.2, forward direction
  ACCELERATING  — ratio < 0.5, forward, touched in last 7d

Priority score (0–100): higher = intervene sooner.
  25% stage weight (stage_order / max_stage_order)
  30% deal value percentile
  30% velocity weight (category-based)
  15% activity recency weight
"""

from datetime import date
from core.db import execute_sql


def refresh_benchmarks():
    """Rebuild velocity + conversion-rate benchmark tables."""
    execute_sql(
        """
        CREATE OR REPLACE TABLE mv_stage_velocity_benchmarks AS
        SELECT
            dsh.pipeline,
            dsh.to_stage_name,
            dsh.stage_order_to AS step_sequence,
            COUNT(*) AS sample_size,
            quantile_cont(dsh.days_in_stage, 0.5) AS median_days,
            quantile_cont(dsh.days_in_stage, 0.25) AS p25_days,
            quantile_cont(dsh.days_in_stage, 0.75) AS p75_days,
            quantile_cont(dsh.days_in_stage, 0.9) AS p90_days
        FROM deal_stage_history dsh
        JOIN deals d ON d.id = dsh.deal_id
        LEFT JOIN dim_stage s ON d.dealstage = s.stage_id
        WHERE s.is_won
          AND dsh.days_in_stage IS NOT NULL
          AND dsh.stage_order_to != 99
          AND dsh.direction NOT IN ('STALLED', 'BACKWARD')
        GROUP BY dsh.pipeline, dsh.to_stage_name, dsh.stage_order_to
        HAVING COUNT(*) >= 3
        """
    )
    rows = execute_sql("SELECT COUNT(*) FROM mv_stage_velocity_benchmarks", fetch=True)
    print(f"  mv_stage_velocity_benchmarks rebuilt: {rows[0][0] if rows else 0} rows")

    execute_sql(
        """
        CREATE OR REPLACE TABLE mv_stage_conversion_rates AS
        WITH transitions AS (
            SELECT
                pipeline,
                from_stage_name,
                to_stage_name,
                stage_order_from,
                stage_order_to,
                direction,
                COUNT(*) AS transition_count
            FROM deal_stage_history
            WHERE direction IN ('FORWARD', 'BACKWARD', 'TERMINAL')
              AND from_stage_name IS NOT NULL
            GROUP BY pipeline, from_stage_name, to_stage_name,
                     stage_order_from, stage_order_to, direction
        ),
        stage_totals AS (
            SELECT pipeline, from_stage_name, SUM(transition_count) AS total_exits
            FROM transitions
            GROUP BY pipeline, from_stage_name
        )
        SELECT
            t.pipeline,
            t.from_stage_name,
            t.to_stage_name,
            t.stage_order_from,
            t.stage_order_to,
            t.direction,
            t.transition_count,
            st.total_exits,
            ROUND(t.transition_count * 100.0 / NULLIF(st.total_exits, 0), 2) AS transition_pct
        FROM transitions t
        JOIN stage_totals st
          ON st.pipeline = t.pipeline
         AND st.from_stage_name = t.from_stage_name
        """
    )
    rows = execute_sql("SELECT COUNT(*) FROM mv_stage_conversion_rates", fetch=True)
    print(f"  mv_stage_conversion_rates rebuilt: {rows[0][0] if rows else 0} rows")


def build_velocity_scores():
    """
    Insert today's rpt_deal_velocity rows for all open deals.
    Idempotent — deletes today's rows first.

    Advanced scoring modifiers (on top of base score):
      Whale Multiplier   — amount > 3× avg open deal: stall threshold raised to 3.5×
      P90 Zombie Decay   — actual_days > p90_days from v_golden_path_benchmarks: score × 0.4
      Path Penalty       — any BACKWARD transition in history: +20 to raw score
    """
    today = date.today().isoformat()
    execute_sql(f"DELETE FROM rpt_deal_velocity WHERE snapshot_date = '{today}'")

    execute_sql(f"""
        INSERT INTO rpt_deal_velocity (
            snapshot_date, deal_id, dealname, pipeline, deal_owner, amount,
            current_stage_name, current_stage_order,
            stage_entered_at, actual_days_in_stage,
            expected_days_in_stage, velocity_ratio, benchmark_source,
            last_transition_direction, backward_transitions_count,
            days_since_last_activity, engagement_health,
            velocity_category, priority_score, intervention_reason,
            expected_close_date, is_close_date_slipped,
            is_whale, is_zombie, p90_days, path_penalty_applied
        )
        WITH open_deals AS (
            SELECT
                d.id AS deal_id,
                d.dealname,
                d.pipeline,
                d.deal_owner,
                -- currency-quarantined (mirrors DEALS_CLS.amount_usd; this builder
                -- joins deals directly). Non-USD -> NULL so a non-USD face value
                -- neither inflates the whale-threshold average nor flags itself as
                -- a whale, and the per-deal amount shown on Deal Risk stays honest.
                CASE WHEN d.deal_currency IS NULL OR UPPER(TRIM(d.deal_currency)) = 'USD'
                     THEN TRY_CAST(d.amount AS DOUBLE) END AS amount,
                d.dealstage_name AS current_stage_name,
                s.canonical_order AS current_stage_order,
                COALESCE(s.is_stalled, FALSE) AS cls_stalled,
                d.closedate::DATE AS expected_close_date
            FROM deals d
            LEFT JOIN dim_stage s ON d.dealstage = s.stage_id
            WHERE d.pipeline IS NOT NULL
              -- fail-safe: a stage_id missing from dim_stage is EXCLUDED from
              -- open-deal scoring (NULL→TRUE), not silently treated as open.
              AND NOT COALESCE(s.is_won, TRUE)
              AND NOT COALESCE(s.is_lost, TRUE)
        ),
        -- Whale threshold: 3× average open deal amount
        whale_threshold AS (
            SELECT 3.0 * AVG(COALESCE(amount, 0)) AS threshold
            FROM open_deals
        ),
        -- Most recent open stage residency
        current_stage AS (
            SELECT DISTINCT ON (deal_id)
                deal_id,
                entered_at AS stage_entered_at,
                direction  AS last_transition_direction
            FROM deal_stage_history
            WHERE exited_at IS NULL
            ORDER BY deal_id, entered_at DESC
        ),
        -- Backward transition count per deal
        backward_counts AS (
            SELECT deal_id, COUNT(*) AS backward_transitions_count
            FROM deal_stage_history
            WHERE direction = 'BACKWARD'
            GROUP BY deal_id
        ),
        -- Last activity per open deal
        last_act AS (
            SELECT DISTINCT ON (deal_id)
                deal_id,
                CASE WHEN hs_timestamp IS NOT NULL
                     THEN (CURRENT_DATE - hs_timestamp::DATE)::INTEGER END
                    AS days_since_last_activity,
                CASE
                    WHEN hs_timestamp IS NULL THEN 'NO ACTIVITY'
                    WHEN (CURRENT_DATE - hs_timestamp::DATE) > 14 THEN 'GOING COLD'
                    WHEN (CURRENT_DATE - hs_timestamp::DATE) > 7  THEN 'WARM'
                    ELSE 'ACTIVE'
                END AS engagement_health
            FROM activities
            WHERE deal_id IS NOT NULL
            ORDER BY deal_id, hs_timestamp DESC
        ),
        -- Benchmark: try pipeline+stage first, fall back to cross-pipeline avg, then 14d default
        benchmarks AS (
            SELECT
                od.deal_id,
                COALESCE(b1.median_days, b2.median_days, 14) AS expected_days,
                COALESCE(b1.p90_days,    b2.p90_days)        AS p90_days,
                CASE
                    WHEN b1.median_days IS NOT NULL THEN 'PIPELINE_STAGE'
                    WHEN b2.median_days IS NOT NULL THEN 'CROSS_PIPELINE'
                    ELSE 'DEFAULT'
                END AS benchmark_source
            FROM open_deals od
            -- Pipeline-specific benchmark
            LEFT JOIN mv_stage_velocity_benchmarks b1
                ON b1.pipeline = od.pipeline AND b1.to_stage_name = od.current_stage_name
            -- Cross-pipeline fallback
            LEFT JOIN (
                SELECT to_stage_name,
                       AVG(median_days) AS median_days,
                       AVG(p90_days)    AS p90_days
                FROM mv_stage_velocity_benchmarks
                GROUP BY to_stage_name
            ) b2 ON b2.to_stage_name = od.current_stage_name
        ),
        -- Put it all together
        combined AS (
            SELECT
                od.deal_id, od.dealname, od.pipeline, od.deal_owner, od.amount,
                od.current_stage_name,
                od.cls_stalled,
                COALESCE(od.current_stage_order, 99)::SMALLINT AS current_stage_order,
                cs.stage_entered_at,
                CASE WHEN cs.stage_entered_at IS NOT NULL
                     THEN ROUND(
                         EXTRACT(EPOCH FROM (NOW() - cs.stage_entered_at)) / 86400.0,
                     2) END AS actual_days_in_stage,
                bm.expected_days AS expected_days_in_stage,
                bm.p90_days,
                bm.benchmark_source,
                CASE WHEN bm.expected_days > 0 AND cs.stage_entered_at IS NOT NULL
                     THEN ROUND(
                         (EXTRACT(EPOCH FROM (NOW() - cs.stage_entered_at)) / 86400.0 /
                          bm.expected_days)::NUMERIC,
                     3) END AS velocity_ratio,
                COALESCE(cs.last_transition_direction, 'INITIAL') AS last_transition_direction,
                COALESCE(bc.backward_transitions_count, 0) AS backward_transitions_count,
                la.days_since_last_activity,
                COALESCE(la.engagement_health, 'NO ACTIVITY') AS engagement_health,
                od.expected_close_date,
                COALESCE(od.expected_close_date IS NOT NULL
                    AND od.expected_close_date < CURRENT_DATE, FALSE) AS is_close_date_slipped,
                -- Whale flag: amount > 3× avg of all open deals
                COALESCE(od.amount, 0) > wt.threshold AS is_whale
            FROM open_deals od
            CROSS JOIN whale_threshold wt
            LEFT JOIN current_stage  cs ON cs.deal_id = od.deal_id
            LEFT JOIN backward_counts bc ON bc.deal_id = od.deal_id
            LEFT JOIN last_act        la ON la.deal_id = od.deal_id
            LEFT JOIN benchmarks      bm ON bm.deal_id = od.deal_id
        ),
        -- Assign velocity category (whales use a 3.5× stall threshold instead of 2.0×)
        categorized AS (
            SELECT *,
                CASE
                    WHEN last_transition_direction = 'BACKWARD'
                        THEN 'REGRESSED'
                    WHEN cls_stalled
                      OR (is_whale AND COALESCE(velocity_ratio, 0) > 3.5)
                      OR (NOT is_whale AND COALESCE(velocity_ratio, 0) > 2.0)
                      OR COALESCE(days_since_last_activity, 999) >= 15
                        THEN 'STALLED'
                    WHEN COALESCE(velocity_ratio, 0) BETWEEN 1.2 AND 2.0
                      OR (days_since_last_activity BETWEEN 8 AND 14)
                        THEN 'SLOWING'
                    WHEN COALESCE(velocity_ratio, 1.0) < 0.5
                      AND last_transition_direction IN ('INITIAL','FORWARD')
                      AND COALESCE(days_since_last_activity, 999) <= 7
                        THEN 'ACCELERATING'
                    ELSE 'ON_TRACK'
                END AS velocity_category,
                -- Zombie: actual days exceeds P90 benchmark (past 90th pct of even worst won deals)
                COALESCE(
                    p90_days IS NOT NULL
                    AND actual_days_in_stage IS NOT NULL
                    AND actual_days_in_stage > p90_days,
                    FALSE
                ) AS is_zombie,
                -- Path penalty applied when any backward transition exists
                backward_transitions_count > 0 AS path_penalty_applied
            FROM combined
        )
        SELECT
            '{today}'::DATE AS snapshot_date,
            c.deal_id, c.dealname, c.pipeline, c.deal_owner, c.amount,
            c.current_stage_name, c.current_stage_order,
            c.stage_entered_at, c.actual_days_in_stage, c.expected_days_in_stage,
            c.velocity_ratio, c.benchmark_source,
            c.last_transition_direction, c.backward_transitions_count,
            c.days_since_last_activity, c.engagement_health,
            c.velocity_category,

            -- Advanced priority score 0-100 (higher = intervene sooner)
            -- Formula: ratio_weight + stage_weight + velocity_weight + activity_weight + path_penalty
            -- Zombie decay: × 0.4 if actual_days > p90
            ROUND(LEAST(100, GREATEST(0,
                (
                    -- ratio weight: how far over expected stage time
                    COALESCE(
                        EXTRACT(EPOCH FROM (NOW() - c.stage_entered_at)) / 86400.0
                        / NULLIF(c.expected_days_in_stage, 0) * 20,
                        10
                    ) +

                    -- stage weight: later stages = higher urgency (max ~90 at stage 9)
                    COALESCE(c.current_stage_order, 1)::NUMERIC * 10 +

                    -- velocity weight
                    CASE c.velocity_category
                        WHEN 'REGRESSED'    THEN 30
                        WHEN 'STALLED'      THEN 25
                        WHEN 'SLOWING'      THEN 15
                        WHEN 'ON_TRACK'     THEN 5
                        WHEN 'ACCELERATING' THEN 0
                        ELSE 10
                    END +

                    -- activity recency weight
                    CASE
                        WHEN c.days_since_last_activity IS NULL
                          OR c.days_since_last_activity >= 15 THEN 15
                        WHEN c.days_since_last_activity >= 8  THEN 8
                        WHEN c.days_since_last_activity >= 4  THEN 3
                        ELSE 0
                    END +

                    -- path penalty: +20 if any backward transition
                    CASE WHEN c.path_penalty_applied THEN 20 ELSE 0 END
                ) * CASE WHEN c.is_zombie THEN 0.4 ELSE 1.0 END
            ))::NUMERIC, 2) AS priority_score,

            -- Intervention reason (human-readable)
            CASE
                WHEN c.velocity_category = 'REGRESSED'
                    THEN 'Deal moved backward — needs immediate review'
                WHEN c.current_stage_name ILIKE '%ghosted%'
                    THEN 'Deal is Ghosted — no contact'
                WHEN c.current_stage_name ILIKE '%stalled%'
                    THEN 'Deal is Stalled — awaiting direction'
                WHEN c.current_stage_name ILIKE '%on hold%'
                    THEN 'Deal is On Hold — reactivation needed'
                WHEN c.is_close_date_slipped
                    THEN 'Close date has passed — update or re-forecast'
                WHEN c.is_zombie
                    THEN 'Zombie deal — exceeded P90 stage benchmark (deprioritised)'
                WHEN COALESCE(c.days_since_last_activity, 999) >= 15
                    THEN format('No activity for %s days', c.days_since_last_activity)
                WHEN COALESCE(c.velocity_ratio, 0) > 2.0
                    THEN ROUND(c.velocity_ratio::NUMERIC, 1)::TEXT || 'x over expected stage time'
                WHEN c.velocity_category = 'SLOWING'
                    THEN 'Slowing — check in with rep'
                ELSE NULL
            END AS intervention_reason,

            c.expected_close_date,
            c.is_close_date_slipped,
            c.is_whale,
            c.is_zombie,
            c.p90_days,
            c.path_penalty_applied
        FROM categorized c
        ORDER BY priority_score DESC
    """)

    rows = execute_sql(
        f"SELECT COUNT(*), AVG(priority_score) FROM rpt_deal_velocity WHERE snapshot_date = '{today}'",
        fetch=True,
    )
    if rows and rows[0][0]:
        print(
            f"  rpt_deal_velocity: {rows[0][0]} deals scored, avg priority {round(float(rows[0][1] or 0), 1)}"
        )


def run_etl():
    today = date.today().isoformat()
    print("\n=== Velocity ETL ===")
    refresh_benchmarks()
    build_velocity_scores()
    print("Velocity ETL complete")


if __name__ == "__main__":
    run_etl()
