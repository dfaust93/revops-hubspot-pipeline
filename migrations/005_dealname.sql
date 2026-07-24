-- =============================================================================
-- 005_dealname.sql
-- Adds dealname to deal_stage_history; creates rpt_forecast_detail and
-- rpt_deal_stage_time_detail for deal-level drill-down.
-- Legacy Postgres migration (unused in DuckDB-only mode).
-- =============================================================================

-- ── deal_stage_history: add dealname ─────────────────────────────────────────
ALTER TABLE deal_stage_history ADD COLUMN IF NOT EXISTS dealname VARCHAR(512);

-- Backfill from deals table
UPDATE deal_stage_history dsh
SET dealname = d.dealname
FROM deals d
WHERE dsh.deal_id = d.id
  AND dsh.dealname IS NULL;


-- ── rpt_forecast_detail — deal-level forecast breakdown ──────────────────────
-- One row per open deal per day. Companion to rpt_forecast_summary.
-- Shows individual deals behind each owner's forecast rollup.
CREATE TABLE IF NOT EXISTS rpt_forecast_detail (
    snapshot_date            DATE         NOT NULL,
    deal_id                  VARCHAR(32)  NOT NULL,
    dealname                 VARCHAR(512),
    pipeline                 VARCHAR(128) NOT NULL,
    deal_owner               VARCHAR(128),
    amount                   NUMERIC(15,2),
    probability              NUMERIC(6,2),
    weighted_amount          NUMERIC(15,2),   -- COALESCE(hs_forecast_amount, amount × prob/100)
    hs_forecast_amount       NUMERIC(15,2),   -- rep's manual override, NULL if not set
    closedate                DATE,
    is_close_date_slipped    BOOLEAN DEFAULT FALSE,
    current_stage_name       VARCHAR(128),
    days_in_current_stage    INTEGER,
    computed_at              TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (snapshot_date, deal_id)
);
CREATE INDEX IF NOT EXISTS idx_rfd_date  ON rpt_forecast_detail(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_rfd_owner ON rpt_forecast_detail(snapshot_date, deal_owner);


-- ── rpt_deal_stage_time_detail — deal-level stage dwell from history ──────────
-- One row per completed stage residency (exited_at IS NOT NULL), forward only.
-- Shows which specific deals are outliers vs the benchmark.
CREATE TABLE IF NOT EXISTS rpt_deal_stage_time_detail (
    deal_id               VARCHAR(32)  NOT NULL,
    dealname              VARCHAR(512),
    pipeline              VARCHAR(128) NOT NULL,
    deal_owner            VARCHAR(128),
    stage_name            VARCHAR(128) NOT NULL,
    stage_order           SMALLINT,
    direction             VARCHAR(16),
    entered_at            TIMESTAMPTZ  NOT NULL,
    exited_at             TIMESTAMPTZ,
    days_in_stage         NUMERIC(8,2),
    median_days_benchmark NUMERIC(8,2),   -- from mv_stage_velocity_benchmarks
    p90_days_benchmark    NUMERIC(8,2),
    vs_median_ratio       NUMERIC(8,3),   -- days_in_stage / median_days_benchmark
    is_outlier            BOOLEAN DEFAULT FALSE,  -- actual > p90
    computed_at           TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (deal_id, entered_at)
);
CREATE INDEX IF NOT EXISTS idx_rdstd_pipeline ON rpt_deal_stage_time_detail(pipeline, stage_name);
CREATE INDEX IF NOT EXISTS idx_rdstd_owner    ON rpt_deal_stage_time_detail(deal_owner);
CREATE INDEX IF NOT EXISTS idx_rdstd_outlier  ON rpt_deal_stage_time_detail(is_outlier) WHERE is_outlier = TRUE;
