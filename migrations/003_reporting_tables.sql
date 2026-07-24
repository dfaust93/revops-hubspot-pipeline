-- =============================================================================
-- 003_reporting_tables.sql
-- Updates mv_stage_velocity_benchmarks to include p90/step_sequence, adds
-- mv_stage_conversion_rates, rpt_pipeline_summary, rpt_sales_velocity_kpi,
-- and rpt_deal_activity_engagement.
-- Legacy Postgres migration (unused in DuckDB-only mode).
-- =============================================================================

-- ── Rebuild mv_stage_velocity_benchmarks with p90_days + step_sequence ────────
-- Drop the existing MV (created in 002 without p90_days / step_sequence)
-- and recreate it so velocity scoring can use the zombie threshold.
DROP MATERIALIZED VIEW IF EXISTS mv_stage_velocity_benchmarks;

CREATE MATERIALIZED VIEW mv_stage_velocity_benchmarks AS
SELECT
    dsh.pipeline,
    dsh.to_stage_name,
    dsh.stage_order_to                                                        AS step_sequence,
    COUNT(*)                                                                  AS sample_size,
    PERCENTILE_CONT(0.5)  WITHIN GROUP (ORDER BY dsh.days_in_stage)          AS median_days,
    PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY dsh.days_in_stage)          AS p25_days,
    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY dsh.days_in_stage)          AS p75_days,
    PERCENTILE_CONT(0.9)  WITHIN GROUP (ORDER BY dsh.days_in_stage)          AS p90_days
FROM deal_stage_history dsh
JOIN deals d ON d.id = dsh.deal_id
WHERE (d.is_won = TRUE OR d.dealstage_name ILIKE '%won%')
  AND dsh.days_in_stage IS NOT NULL
  AND dsh.stage_order_to != 99
  AND dsh.direction NOT IN ('STALLED', 'BACKWARD')
GROUP BY dsh.pipeline, dsh.to_stage_name, dsh.stage_order_to
HAVING COUNT(*) >= 3
WITH NO DATA;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mvsvb_pk
    ON mv_stage_velocity_benchmarks(pipeline, to_stage_name);

-- Populate immediately (this run creates the MV, so skip CONCURRENTLY)
REFRESH MATERIALIZED VIEW mv_stage_velocity_benchmarks;


-- ── Stage conversion rates ────────────────────────────────────────────────────
-- Transition probabilities between stages, built from deal_stage_history.
-- Refreshed nightly alongside mv_stage_velocity_benchmarks.
DROP MATERIALIZED VIEW IF EXISTS mv_stage_conversion_rates;

CREATE MATERIALIZED VIEW mv_stage_conversion_rates AS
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
   AND st.from_stage_name = t.from_stage_name;

-- direction included because the same (from, to) pair can appear as both FORWARD and BACKWARD
CREATE UNIQUE INDEX IF NOT EXISTS idx_mvcr_pk
    ON mv_stage_conversion_rates(pipeline, from_stage_name, to_stage_name, direction);

REFRESH MATERIALIZED VIEW mv_stage_conversion_rates;


-- ── rpt_pipeline_summary — daily funnel health snapshot ──────────────────────
CREATE TABLE IF NOT EXISTS rpt_pipeline_summary (
    snapshot_date          DATE         NOT NULL,
    pipeline               VARCHAR(128) NOT NULL,
    stage_name             VARCHAR(128) NOT NULL,
    stage_order            SMALLINT,
    deal_count             INTEGER      NOT NULL DEFAULT 0,
    total_value            NUMERIC(18,2),
    weighted_value         NUMERIC(18,2),   -- amount × probability
    avg_deal_age_days      NUMERIC(8,1),
    median_deal_age_days   NUMERIC(8,1),
    stalled_count          INTEGER DEFAULT 0,
    going_cold_count       INTEGER DEFAULT 0,
    computed_at            TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (snapshot_date, pipeline, stage_name)
);
CREATE INDEX IF NOT EXISTS idx_rps_date ON rpt_pipeline_summary(snapshot_date);


-- ── rpt_sales_velocity_kpi — per owner/pipeline daily KPIs ───────────────────
CREATE TABLE IF NOT EXISTS rpt_sales_velocity_kpi (
    snapshot_date              DATE         NOT NULL,
    pipeline                   VARCHAR(128) NOT NULL,
    deal_owner                 VARCHAR(128) NOT NULL,
    total_open_deals           INTEGER      DEFAULT 0,
    total_open_value           NUMERIC(18,2),
    avg_days_in_current_stage  NUMERIC(8,1),
    avg_sales_cycle_days       NUMERIC(8,1),   -- won deals only
    win_rate_pct               NUMERIC(6,2),
    avg_stage_conversion_speed NUMERIC(8,1),   -- avg days per forward transition
    backward_transition_rate   NUMERIC(6,2),   -- % of transitions that are backward
    deals_going_cold_count     INTEGER DEFAULT 0,
    computed_at                TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (snapshot_date, pipeline, deal_owner)
);
CREATE INDEX IF NOT EXISTS idx_rsvk_date  ON rpt_sales_velocity_kpi(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_rsvk_owner ON rpt_sales_velocity_kpi(snapshot_date, deal_owner);


-- ── rpt_deal_activity_engagement — deal-level engagement (rebuilt daily) ──────
CREATE TABLE IF NOT EXISTS rpt_deal_activity_engagement (
    snapshot_date            DATE         NOT NULL,
    deal_id                  VARCHAR(32)  NOT NULL,
    dealname                 VARCHAR(256),
    pipeline                 VARCHAR(128) NOT NULL,
    current_stage_name       VARCHAR(128),
    deal_owner               VARCHAR(128),
    amount                   NUMERIC(15,2),
    days_since_last_touch    INTEGER,
    last_activity_type       VARCHAR(64),
    activity_density_30d     INTEGER,         -- activity count in last 30 days
    activity_density_stage   INTEGER,         -- activity count since entered current stage
    first_activity_date      TIMESTAMPTZ,
    last_activity_date       TIMESTAMPTZ,
    engagement_score         NUMERIC(6,2),    -- composite: recency + frequency + type mix
    touch_frequency_per_week NUMERIC(6,2),
    computed_at              TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (snapshot_date, deal_id)
);
CREATE INDEX IF NOT EXISTS idx_rdae_date  ON rpt_deal_activity_engagement(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_rdae_owner ON rpt_deal_activity_engagement(snapshot_date, deal_owner);
