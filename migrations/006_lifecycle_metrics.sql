-- =============================================================================
-- 006_lifecycle_metrics.sql
-- Lifecycle metrics tables: dwell time, transition rates, velocity detail.
-- Run after 003_reporting_tables.sql and 002_stage_history.sql.
-- =============================================================================

-- ── Stage dwell time (from deal_stage_history) ───────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_stage_dwell_time (
    pipeline               VARCHAR(128) NOT NULL,
    stage_name             VARCHAR(128) NOT NULL,
    stage_order            SMALLINT,
    sample_size            INTEGER      NOT NULL DEFAULT 0,
    avg_days_in_stage      NUMERIC(10,2),
    median_days_in_stage   NUMERIC(10,2),
    p90_days_in_stage      NUMERIC(10,2),
    min_days_in_stage      NUMERIC(10,2),
    max_days_in_stage      NUMERIC(10,2),
    computed_at            TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (pipeline, stage_name)
);

-- ── Stage conversion rates (from deal_stage_history transitions) ─────────────
CREATE TABLE IF NOT EXISTS rpt_stage_conversion_rates (
    pipeline          VARCHAR(128) NOT NULL,
    from_stage_name   VARCHAR(128) NOT NULL,
    to_stage_name     VARCHAR(128) NOT NULL,
    stage_order_from  SMALLINT,
    stage_order_to    SMALLINT,
    direction         VARCHAR(16)  NOT NULL,
    transition_count  INTEGER      NOT NULL DEFAULT 0,
    total_exits       INTEGER      NOT NULL DEFAULT 0,
    transition_pct    NUMERIC(6,2),
    computed_at       TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (pipeline, from_stage_name, to_stage_name, direction)
);

-- ── Velocity detail (won deals, grouped by pipeline/owner/source) ────────────
CREATE TABLE IF NOT EXISTS rpt_pipeline_velocity_detail (
    snapshot_date        DATE         NOT NULL,
    pipeline             VARCHAR(128) NOT NULL,
    deal_owner           VARCHAR(128) NOT NULL,
    source_channel       VARCHAR(128) NOT NULL,
    deals_measured       INTEGER      NOT NULL DEFAULT 0,
    avg_days_to_close    NUMERIC(10,2),
    median_days_to_close NUMERIC(10,2),
    p90_days_to_close    NUMERIC(10,2),
    min_days_to_close    INTEGER,
    max_days_to_close    INTEGER,
    total_won_value      NUMERIC(15,2),
    computed_at          TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (snapshot_date, pipeline, deal_owner, source_channel)
);
