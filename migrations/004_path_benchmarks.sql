-- =============================================================================
-- 004_path_benchmarks.sql
-- Golden-path benchmarks view + advanced velocity scoring columns.
-- Legacy Postgres migration (unused in DuckDB-only mode).
-- =============================================================================

-- ── v_golden_path_benchmarks — P50/P90 dwell for won deals ───────────────────
-- Used by advanced velocity scoring (zombie threshold = p90_days).
-- Kept as a VIEW (not MV) so it always reflects the latest won-deal history
-- without needing a separate refresh step.
CREATE OR REPLACE VIEW v_golden_path_benchmarks AS
WITH won_paths AS (
    SELECT
        dsh.deal_id,
        dsh.pipeline,
        dsh.to_stage_name,
        sol.stage_order          AS step_sequence,
        dsh.days_in_stage
    FROM deal_stage_history dsh
    JOIN deals d ON d.id = dsh.deal_id
    JOIN stage_order_lookup sol ON sol.stage_name = dsh.to_stage_name
    WHERE (d.is_won = TRUE OR d.dealstage_name ILIKE '%won%')
      AND dsh.days_in_stage IS NOT NULL
      AND dsh.direction NOT IN ('STALLED', 'BACKWARD')
)
SELECT
    pipeline,
    to_stage_name,
    step_sequence,
    COUNT(*)                                                                  AS sample_size,
    PERCENTILE_CONT(0.5)  WITHIN GROUP (ORDER BY days_in_stage)              AS median_days,
    PERCENTILE_CONT(0.9)  WITHIN GROUP (ORDER BY days_in_stage)              AS p90_days,
    PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY days_in_stage)              AS p25_days,
    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY days_in_stage)              AS p75_days,
    AVG(days_in_stage)                                                        AS avg_days
FROM won_paths
GROUP BY pipeline, to_stage_name, step_sequence
HAVING COUNT(*) >= 3;


-- ── Add advanced scoring columns to rpt_deal_velocity ────────────────────────
-- These are populated by analytics/velocity.py once advanced scoring is live.
ALTER TABLE rpt_deal_velocity
    ADD COLUMN IF NOT EXISTS is_whale             BOOLEAN DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS is_zombie            BOOLEAN DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS p90_days             NUMERIC(8,2),
    ADD COLUMN IF NOT EXISTS path_penalty_applied BOOLEAN DEFAULT FALSE;
