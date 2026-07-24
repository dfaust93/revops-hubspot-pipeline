-- =============================================================================
-- 002_stage_history.sql
-- Stage transition tracking: history table, lookup seed, trigger, velocity table.
-- Legacy Postgres migration (unused in DuckDB-only mode).
-- =============================================================================

-- ── Stage order lookup (seed data for trigger + analytics) ───────────────────
CREATE TABLE IF NOT EXISTS stage_order_lookup (
    stage_name      VARCHAR(128) PRIMARY KEY,
    stage_order     SMALLINT NOT NULL,
    is_terminal     BOOLEAN NOT NULL DEFAULT FALSE,
    is_stalled_type BOOLEAN NOT NULL DEFAULT FALSE
);

INSERT INTO stage_order_lookup (stage_name, stage_order, is_terminal, is_stalled_type) VALUES
    ('Meeting Setup',                1, FALSE, FALSE),
    ('Intro Completed',              1, FALSE, FALSE),
    ('Connected',                    1, FALSE, FALSE),
    ('Appointment Scheduled',        1, FALSE, FALSE),
    ('Demo Presented',               2, FALSE, FALSE),
    ('Intro Done',                   2, FALSE, FALSE),
    ('Requirement Gathered',         2, FALSE, FALSE),
    ('Demo Completed',               2, FALSE, FALSE),
    ('Requirements Collected',       3, FALSE, FALSE),
    ('Requirement Definition',       3, FALSE, FALSE),
    ('Questionnaire',                3, FALSE, FALSE),
    ('Preliminary Quote Submitted',  3, FALSE, FALSE),
    ('NDA',                          4, FALSE, FALSE),
    ('Trial/POC',                    4, FALSE, FALSE),
    ('Free Trial Stage',             4, FALSE, FALSE),
    ('POC',                          4, FALSE, FALSE),
    ('POC (mindox)',                 4, FALSE, FALSE),
    ('Free Trial',                   4, FALSE, FALSE),
    ('Receive Samples (mindox)',     4, FALSE, FALSE),
    ('Proposal Stage',               5, FALSE, FALSE),
    ('Proposal Submitted',           5, FALSE, FALSE),
    ('Commercials',                  5, FALSE, FALSE),
    ('Term Sheet',                   5, FALSE, FALSE),
    ('Contract Sent',                6, FALSE, FALSE),
    ('Contract',                     6, FALSE, FALSE),
    ('Service Agreement',            6, FALSE, FALSE),
    ('Closed Won',                   7, TRUE,  FALSE),
    ('Closed won',                   7, TRUE,  FALSE),
    ('Closed Lost',                  8, TRUE,  FALSE),
    ('Closed lost',                  8, TRUE,  FALSE),
    ('On Hold - Revisit Later',      9, FALSE, TRUE),
    ('Stalled - Awaiting Direction', 10, FALSE, TRUE),
    ('Inactive',                     10, FALSE, TRUE),
    ('Ghosted',                      11, FALSE, TRUE)
ON CONFLICT (stage_name) DO NOTHING;

-- ── Deal stage history ────────────────────────────────────────────────────────
-- One row per stage residency per deal.
-- entered_at + exited_at give exact dwell time once a deal moves on.
-- exited_at IS NULL  → deal is currently in this stage.
CREATE TABLE IF NOT EXISTS deal_stage_history (
    id               BIGSERIAL PRIMARY KEY,
    deal_id          VARCHAR(32) NOT NULL,
    pipeline         VARCHAR(128) NOT NULL,
    from_stage_id    VARCHAR(32),
    from_stage_name  VARCHAR(128),
    to_stage_id      VARCHAR(32) NOT NULL,
    to_stage_name    VARCHAR(128) NOT NULL,
    stage_order_from SMALLINT,
    stage_order_to   SMALLINT NOT NULL,
    entered_at       TIMESTAMPTZ NOT NULL,
    exited_at        TIMESTAMPTZ,
    days_in_stage    NUMERIC(8,2),       -- NULL until exited
    direction        VARCHAR(16) NOT NULL
        CHECK (direction IN ('INITIAL','FORWARD','BACKWARD','STALLED','TERMINAL')),
    source_type      VARCHAR(32),        -- BACKFILL / TRIGGER / API
    amount_at_change NUMERIC(15,2),
    amount_at_change_usd NUMERIC(15,2),
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (deal_id, entered_at)
);
CREATE INDEX IF NOT EXISTS idx_dsh_deal_id   ON deal_stage_history(deal_id);
CREATE INDEX IF NOT EXISTS idx_dsh_open      ON deal_stage_history(deal_id) WHERE exited_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_dsh_benchmark ON deal_stage_history(pipeline, to_stage_name)
    WHERE days_in_stage IS NOT NULL;

-- ── Trigger: capture stage transitions in real time ───────────────────────────
-- Fires AFTER UPDATE OF dealstage_name ON deals.
-- Closes the previous open history row and opens a new one.
CREATE OR REPLACE FUNCTION fn_capture_stage_transition()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    v_from_order  SMALLINT;
    v_to_order    SMALLINT;
    v_direction   VARCHAR(16);
    v_prev_id     BIGINT;
BEGIN
    -- Only act when the stage name actually changed
    IF NEW.dealstage_name IS NOT DISTINCT FROM OLD.dealstage_name THEN
        RETURN NEW;
    END IF;

    -- Lookup stage orders
    SELECT stage_order INTO v_from_order FROM stage_order_lookup WHERE stage_name = OLD.dealstage_name;
    SELECT stage_order INTO v_to_order   FROM stage_order_lookup WHERE stage_name = NEW.dealstage_name;

    -- Determine direction
    IF v_to_order IN (SELECT stage_order FROM stage_order_lookup WHERE is_terminal) THEN
        v_direction := 'TERMINAL';
    ELSIF v_from_order IS NULL OR v_to_order IS NULL THEN
        v_direction := 'FORWARD';  -- unknown stages, assume forward
    ELSIF v_to_order > v_from_order THEN
        v_direction := 'FORWARD';
    ELSIF v_to_order < v_from_order THEN
        v_direction := 'BACKWARD';
    ELSE
        v_direction := 'STALLED';
    END IF;

    -- Close the currently-open history row
    UPDATE deal_stage_history
    SET
        exited_at     = NOW(),
        days_in_stage = EXTRACT(EPOCH FROM (NOW() - entered_at)) / 86400.0
    WHERE deal_id = NEW.id
      AND exited_at IS NULL
    RETURNING id INTO v_prev_id;

    -- Open a new history row
    INSERT INTO deal_stage_history (
        deal_id, pipeline, from_stage_id, from_stage_name,
        to_stage_id, to_stage_name,
        stage_order_from, stage_order_to,
        entered_at, direction, source_type
    ) VALUES (
        NEW.id,
        NEW.pipeline,
        OLD.dealstage,
        OLD.dealstage_name,
        NEW.dealstage,
        NEW.dealstage_name,
        v_from_order,
        COALESCE(v_to_order, 99),
        NOW(),
        v_direction,
        'TRIGGER'
    );

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_stage_transition ON deals;
CREATE TRIGGER trg_stage_transition
    AFTER UPDATE OF dealstage_name ON deals
    FOR EACH ROW EXECUTE FUNCTION fn_capture_stage_transition();

-- ── Benchmark materialized view ───────────────────────────────────────────────
-- Median days per stage for closed-won deals only.
-- Refreshed nightly by analytics/velocity.py.
DROP MATERIALIZED VIEW IF EXISTS mv_stage_velocity_benchmarks;
CREATE MATERIALIZED VIEW mv_stage_velocity_benchmarks AS
SELECT
    dsh.pipeline,
    dsh.to_stage_name,
    COUNT(*)                                                              AS sample_size,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY dsh.days_in_stage)       AS median_days,
    PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY dsh.days_in_stage)      AS p25_days,
    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY dsh.days_in_stage)      AS p75_days
FROM deal_stage_history dsh
JOIN deals d ON d.id = dsh.deal_id
WHERE (d.is_won = TRUE
       OR d.dealstage_name ILIKE '%won%')
  AND dsh.days_in_stage IS NOT NULL
  AND dsh.direction NOT IN ('STALLED', 'BACKWARD')
GROUP BY dsh.pipeline, dsh.to_stage_name
HAVING COUNT(*) >= 3
WITH NO DATA;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mvsvb_pk
    ON mv_stage_velocity_benchmarks(pipeline, to_stage_name);

-- ── Deal velocity table (append-only daily snapshot) ─────────────────────────
-- One row per open deal per day, scored and ranked.
CREATE TABLE IF NOT EXISTS rpt_deal_velocity (
    id                          BIGSERIAL PRIMARY KEY,
    snapshot_date               DATE NOT NULL DEFAULT CURRENT_DATE,
    deal_id                     VARCHAR(32) NOT NULL,
    dealname                    VARCHAR(512),
    pipeline                    VARCHAR(128) NOT NULL,
    deal_owner                  VARCHAR(128),
    amount                      NUMERIC(15,2),
    current_stage_name          VARCHAR(128) NOT NULL,
    current_stage_order         SMALLINT NOT NULL,
    stage_entered_at            TIMESTAMPTZ,
    actual_days_in_stage        NUMERIC(8,2),
    expected_days_in_stage      NUMERIC(8,2),
    velocity_ratio              NUMERIC(8,3),
    benchmark_source            VARCHAR(32),  -- PIPELINE_STAGE / CROSS_PIPELINE / DEFAULT
    last_transition_direction   VARCHAR(16),
    backward_transitions_count  INTEGER DEFAULT 0,
    days_since_last_activity    INTEGER,
    engagement_health           VARCHAR(32),
    velocity_category           VARCHAR(16) NOT NULL,
    priority_score              NUMERIC(6,2) NOT NULL,
    intervention_reason         TEXT,
    expected_close_date         DATE,
    is_close_date_slipped       BOOLEAN DEFAULT FALSE,
    computed_at                 TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (deal_id, snapshot_date)
);
CREATE INDEX IF NOT EXISTS idx_rdv_priority ON rpt_deal_velocity(snapshot_date, priority_score DESC);
CREATE INDEX IF NOT EXISTS idx_rdv_category ON rpt_deal_velocity(snapshot_date, velocity_category);
CREATE INDEX IF NOT EXISTS idx_rdv_owner    ON rpt_deal_velocity(snapshot_date, deal_owner);
