-- =============================================================================
-- 001_initial_schema.sql
-- Core tables + reporting layer for HubSpot deals pipeline.
-- Legacy Postgres schema (unused in DuckDB-only mode).
-- =============================================================================

-- ── ETL watermarks ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS etl_watermarks (
    etl_name    VARCHAR(64) PRIMARY KEY,
    last_run_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Core: deals ───────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS deals (
    id                                  VARCHAR(32) PRIMARY KEY,
    dealname                            VARCHAR(512),
    amount                              NUMERIC(15,2),
    dealstage                           VARCHAR(32),
    dealstage_name                      VARCHAR(128),
    pipeline                            VARCHAR(128),
    closedate                           TIMESTAMPTZ,
    createdate                          TIMESTAMPTZ,
    hs_lastmodifieddate                 TIMESTAMPTZ,
    hs_object_id                        VARCHAR(32),
    deal_owner                          VARCHAR(128),
    deal_currency                       VARCHAR(8),
    hs_forecast_amount                  NUMERIC(15,2),
    probability                         NUMERIC(5,2),
    hs_analytics_source                 VARCHAR(128),
    hs_first_touch_converting_campaign  VARCHAR(256),
    hs_last_touch_converting_campaign   VARCHAR(256),
    is_won                              BOOLEAN,
    is_closed                           BOOLEAN,
    is_loss                             BOOLEAN,
    updated_at                          TIMESTAMPTZ DEFAULT NOW()
);

-- ── Core: companies ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS companies (
    id               VARCHAR(32) PRIMARY KEY,
    name             VARCHAR(512),
    domain           VARCHAR(256),
    industry         VARCHAR(128),
    annualrevenue    NUMERIC(18,2),
    numberofemployees INTEGER,
    city             VARCHAR(128),
    state            VARCHAR(128),
    country          VARCHAR(128),
    phone            VARCHAR(64),
    hs_lead_status   VARCHAR(64),
    hubspot_owner_id VARCHAR(32),
    createdate       TIMESTAMPTZ,
    lastmodifieddate TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

-- ── Core: contacts ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS contacts (
    id               VARCHAR(32) PRIMARY KEY,
    email            VARCHAR(256),
    firstname        VARCHAR(128),
    lastname         VARCHAR(128),
    full_name        VARCHAR(256),
    phone            VARCHAR(64),
    company          VARCHAR(256),
    company_id       VARCHAR(32),
    jobtitle         VARCHAR(256),
    hs_lead_status   VARCHAR(64),
    hs_lead_score    VARCHAR(16),
    lifecyclestage   VARCHAR(64),
    hubspot_owner_id VARCHAR(32),
    createdate       TIMESTAMPTZ,
    lastmodifieddate TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

-- ── Core: activities ──────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS activities (
    id               VARCHAR(32) PRIMARY KEY,
    activity_type    VARCHAR(32),
    activity_created_at TIMESTAMPTZ,
    activity_updated_at TIMESTAMPTZ,
    archived         BOOLEAN,
    hs_timestamp     TIMESTAMPTZ,
    subject          VARCHAR(512),
    body             TEXT,
    direction        VARCHAR(32),
    status           VARCHAR(64),
    outcome          VARCHAR(64),
    location         VARCHAR(256),
    meeting_start    TIMESTAMPTZ,
    meeting_end      TIMESTAMPTZ,
    call_to_number   VARCHAR(64),
    task_priority    VARCHAR(32),
    task_type        VARCHAR(64),
    task_due_date    TIMESTAMPTZ,
    hubspot_owner_id VARCHAR(32),
    deal_id          VARCHAR(32),
    contact_id       VARCHAR(32),
    company_id       VARCHAR(32),
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    ingested_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_activities_deal_id ON activities(deal_id);
CREATE INDEX IF NOT EXISTS idx_activities_type    ON activities(activity_type);
CREATE INDEX IF NOT EXISTS idx_activities_ts      ON activities(hs_timestamp);

CREATE TABLE IF NOT EXISTS activity_associations (
    activity_type        VARCHAR(32) NOT NULL,
    activity_id          VARCHAR(32) NOT NULL,
    object_type          VARCHAR(32) NOT NULL,
    object_id            VARCHAR(32) NOT NULL,
    association_category VARCHAR(64),
    association_type_id  BIGINT,
    association_label    VARCHAR(128),
    is_primary           BOOLEAN DEFAULT FALSE,
    ingested_at          TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (activity_type, activity_id, object_type, object_id, association_type_id)
);

CREATE TABLE IF NOT EXISTS activity_deal_attribution (
    activity_type          VARCHAR(32) NOT NULL,
    activity_id            VARCHAR(32) NOT NULL,
    deal_id                VARCHAR(32),
    attribution_method     VARCHAR(64) NOT NULL,
    attribution_confidence VARCHAR(16) NOT NULL,
    candidate_deal_count   INTEGER NOT NULL,
    computed_at            TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (activity_type, activity_id)
);

-- ── Reporting: pipeline funnel ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_pipeline_funnel (
    pipeline     VARCHAR(128),
    stage_name   VARCHAR(128),
    deal_count   INTEGER,
    total_amount NUMERIC(15,2),
    avg_amount   NUMERIC(15,2),
    created_at   TIMESTAMPTZ DEFAULT NOW()
);

-- ── Reporting: deals by month ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_deals_by_month (
    year_month           VARCHAR(7),
    pipeline             VARCHAR(128),
    deals_created        INTEGER,
    deals_won            INTEGER,
    deals_lost           INTEGER,
    total_pipeline_value NUMERIC(15,2),
    won_value            NUMERIC(15,2),
    lost_value           NUMERIC(15,2),
    avg_deal_size        NUMERIC(15,2),
    created_at           TIMESTAMPTZ DEFAULT NOW()
);

-- ── Reporting: pipeline velocity (time-to-close aggregate) ───────────────────
-- NOTE: renamed from rpt_deal_velocity to avoid collision with the new
--       deal-level velocity table created in 002_stage_history.sql
CREATE TABLE IF NOT EXISTS rpt_pipeline_velocity (
    pipeline          VARCHAR(128),
    deals_measured    INTEGER,
    avg_days_to_close NUMERIC(8,2),
    median_close_time NUMERIC(8,2),
    min_days_to_close INTEGER,
    max_days_to_close INTEGER,
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

-- ── Reporting: owner performance ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_owner_performance (
    owner_id             VARCHAR(128),
    owner_name           VARCHAR(128),
    pipeline             VARCHAR(128),
    total_deals          INTEGER,
    deals_won            INTEGER,
    deals_lost           INTEGER,
    win_rate             NUMERIC(5,2),
    total_pipeline_value NUMERIC(15,2),
    won_value            NUMERIC(15,2),
    lost_value           NUMERIC(15,2),
    avg_deal_size        NUMERIC(15,2),
    created_at           TIMESTAMPTZ DEFAULT NOW()
);

-- ── Reporting: conversion rates ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_conversion_rates (
    pipeline               VARCHAR(128),
    from_stage             VARCHAR(128),
    to_stage               VARCHAR(128),
    deals_in_stage         INTEGER,
    deals_converted        INTEGER,
    conversion_rate_to_won NUMERIC(5,2),
    deals_lost             INTEGER,
    loss_rate              NUMERIC(5,2),
    created_at             TIMESTAMPTZ DEFAULT NOW()
);

-- ── Reporting: daily snapshot (append-only) ───────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_deals_snapshot (
    snapshot_date DATE,
    pipeline      VARCHAR(128),
    stage_name    VARCHAR(128),
    deal_count    INTEGER,
    total_amount  NUMERIC(15,2),
    new_deals     INTEGER,
    won_deals     INTEGER,
    lost_deals    INTEGER,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_snapshot_date ON rpt_deals_snapshot(snapshot_date);

-- ── Analytics: activity by stage ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_activity_by_stage (
    pipeline              VARCHAR(128),
    dealstage_name        VARCHAR(128),
    total_deals           INTEGER,
    total_activities      INTEGER,
    avg_activities_per_deal NUMERIC(8,2),
    calls                 INTEGER,
    emails                INTEGER,
    meetings              INTEGER,
    notes                 INTEGER,
    tasks                 INTEGER
);

-- ── Analytics: win/loss activity comparison ───────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_win_loss_activities (
    pipeline       VARCHAR(128),
    dealstage_name VARCHAR(128),
    num_deals      INTEGER,
    total_value    NUMERIC(15,2),
    avg_deal_size  NUMERIC(15,2),
    total_activities INTEGER,
    avg_activities NUMERIC(8,2),
    calls          INTEGER,
    emails         INTEGER,
    meetings       INTEGER,
    notes          INTEGER,
    deal_outcome   VARCHAR(16)
);

-- ── Analytics: stage conversion ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_stage_conversion (
    pipeline       VARCHAR(128),
    dealstage_name VARCHAR(128),
    num_deals      INTEGER,
    total_value    NUMERIC(15,2),
    avg_amount     NUMERIC(15,2)
);

-- ── Analytics: pipeline health ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_pipeline_health (
    pipeline       VARCHAR(128),
    total_deals    INTEGER,
    pipeline_value NUMERIC(15,2),
    avg_deal_size  NUMERIC(15,2),
    won_value      NUMERIC(15,2),
    lost_value     NUMERIC(15,2),
    closed_deals   INTEGER,
    open_deals     INTEGER,
    win_rate_pct   NUMERIC(5,2)
);

-- ── Analytics: activity summary ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_activity_summary (
    activity_type      VARCHAR(32),
    total_count        INTEGER,
    deals_touched      INTEGER,
    contacts_touched   INTEGER,
    owners_active      INTEGER,
    earliest_activity  TIMESTAMPTZ,
    latest_activity    TIMESTAMPTZ
);

-- ── Analytics: bottleneck analysis ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_bottleneck_analysis (
    pipeline          VARCHAR(128),
    dealstage_name    VARCHAR(128),
    deals_in_stage    INTEGER,
    value_in_stage    NUMERIC(15,2),
    avg_deal_size     NUMERIC(15,2),
    activities_in_stage INTEGER,
    activity_per_deal NUMERIC(8,2),
    win_rate_pct      NUMERIC(5,2),
    loss_rate_pct     NUMERIC(5,2),
    stalled_pct       NUMERIC(5,2),
    bottleneck_status VARCHAR(32)
);

-- ── Analytics: engagement correlation ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_engagement_correlation (
    outcome          VARCHAR(16),
    pipeline         VARCHAR(128),
    num_deals        INTEGER,
    avg_activities   NUMERIC(8,2),
    avg_calls        NUMERIC(8,2),
    avg_emails       NUMERIC(8,2),
    avg_meetings     NUMERIC(8,2),
    avg_notes        NUMERIC(8,2),
    avg_amount       NUMERIC(15,2),
    total_activities INTEGER,
    total_value      NUMERIC(15,2)
);

-- ── Progression: deal stage aging (append-only) ───────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_deal_stage_aging (
    snapshot_date         DATE,
    deal_id               VARCHAR(32),
    dealname              VARCHAR(512),
    pipeline              VARCHAR(128),
    dealstage_name        VARCHAR(128),
    deal_owner            VARCHAR(128),
    amount                NUMERIC(15,2),
    days_in_current_stage INTEGER,
    days_since_created    INTEGER,
    aging_bucket          VARCHAR(32),
    is_stale              BOOLEAN,
    is_slipped            BOOLEAN,
    created_at            TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_aging_date    ON rpt_deal_stage_aging(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_aging_deal_id ON rpt_deal_stage_aging(deal_id);

-- ── Progression: last activity per deal (append-only) ────────────────────────
CREATE TABLE IF NOT EXISTS rpt_deal_last_activity (
    snapshot_date            DATE,
    deal_id                  VARCHAR(32),
    dealname                 VARCHAR(512),
    pipeline                 VARCHAR(128),
    dealstage_name           VARCHAR(128),
    deal_owner               VARCHAR(128),
    amount                   NUMERIC(15,2),
    last_activity_date       TIMESTAMPTZ,
    days_since_last_activity INTEGER,
    last_activity_type       VARCHAR(32),
    total_activities_30d     INTEGER,
    days_to_first_activity   INTEGER,
    engagement_health        VARCHAR(32),
    created_at               TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_last_act_date    ON rpt_deal_last_activity(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_last_act_deal_id ON rpt_deal_last_activity(deal_id);

-- ── Progression: forecast summary ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_forecast_summary (
    pipeline                  VARCHAR(128),
    deal_owner                VARCHAR(128),
    open_deals                INTEGER,
    raw_pipeline_value        NUMERIC(15,2),
    probability_weighted_value NUMERIC(15,2),
    rep_forecast_value        NUMERIC(15,2),
    won_ytd                   NUMERIC(15,2),
    snapshot_date             DATE,
    created_at                TIMESTAMPTZ DEFAULT NOW()
);

-- ── Progression: pipeline delta (WoW) ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_pipeline_delta (
    pipeline            VARCHAR(128),
    stage_name          VARCHAR(128),
    deals_today         INTEGER,
    deals_7d_ago        INTEGER,
    deal_count_delta_7d INTEGER,
    amount_today        NUMERIC(15,2),
    amount_7d_ago       NUMERIC(15,2),
    amount_delta_7d     NUMERIC(15,2),
    amount_delta_pct    NUMERIC(8,2),
    computed_at         TIMESTAMPTZ DEFAULT NOW()
);

-- ── Progression: company deal profile ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_company_deal_profile (
    deal_id              VARCHAR(32),
    dealname             VARCHAR(512),
    pipeline             VARCHAR(128),
    dealstage_name       VARCHAR(128),
    amount               NUMERIC(15,2),
    deal_owner           VARCHAR(128),
    is_won               BOOLEAN,
    is_lost              BOOLEAN,
    company_name         VARCHAR(512),
    industry             VARCHAR(128),
    country              VARCHAR(128),
    city                 VARCHAR(128),
    numberofemployees    INTEGER,
    annualrevenue        NUMERIC(18,2),
    company_size_segment VARCHAR(32),
    revenue_tier         VARCHAR(32),
    created_at           TIMESTAMPTZ DEFAULT NOW()
);

-- ── Progression: source attribution ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_source_attribution (
    pipeline             VARCHAR(128),
    source_channel       VARCHAR(128),
    first_touch_campaign VARCHAR(256),
    total_deals          INTEGER,
    won_deals            INTEGER,
    open_deals           INTEGER,
    total_pipeline_value NUMERIC(15,2),
    won_value            NUMERIC(15,2),
    win_rate_pct         NUMERIC(5,2),
    avg_won_deal_size    NUMERIC(15,2),
    created_at           TIMESTAMPTZ DEFAULT NOW()
);

-- ── Progression: stage time analysis ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rpt_stage_time_analysis (
    pipeline              VARCHAR(128),
    dealstage_name        VARCHAR(128),
    stage_order           INTEGER,
    deals_in_stage        INTEGER,
    avg_deal_age_days     NUMERIC(8,1),
    avg_days_in_stage     NUMERIC(8,1),
    median_days_in_stage  NUMERIC(8,1),
    min_days_in_stage     INTEGER,
    max_days_in_stage     INTEGER,
    avg_amount            NUMERIC(15,2),
    created_at            TIMESTAMPTZ DEFAULT NOW()
);
