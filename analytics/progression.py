"""
analytics/progression.py — Deal progression, aging, forecasting, segmentation tables.
DuckDB-native analytics.
"""

from datetime import date
from core.db import execute_sql
from analytics.pipeline import DEALS_CLS


def _today() -> str:
    return date.today().isoformat()


# Composite weekly-leaderboard weights. Each component is percentile-ranked 0-100
# across reps within a week, then blended by these weights (must sum to 1.0). Tune
# here — the report reads the same vector so the breakdown always matches the score.
LEADERBOARD_WEIGHTS = {
    "bookings": 0.40,
    "pipeline_created": 0.25,
    "net_progressions": 0.20,
    "win_rate": 0.15,
}


def _ensure_tables():
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_deal_stage_aging (
            snapshot_date       DATE,
            deal_id             VARCHAR,
            dealname            VARCHAR,
            pipeline            VARCHAR,
            dealstage_name      VARCHAR,
            deal_owner          VARCHAR,
            amount              DOUBLE,
            days_in_current_stage INTEGER,
            days_since_created  INTEGER,
            aging_bucket        VARCHAR,
            is_stale            BOOLEAN,
            is_slipped          BOOLEAN,
            created_at          TIMESTAMP
        )
        """
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_deal_last_activity (
            snapshot_date            DATE,
            deal_id                  VARCHAR,
            dealname                 VARCHAR,
            pipeline                 VARCHAR,
            dealstage_name           VARCHAR,
            deal_owner               VARCHAR,
            amount                   DOUBLE,
            last_activity_date       TIMESTAMP,
            days_since_last_activity INTEGER,
            last_activity_type       VARCHAR,
            total_activities_30d     INTEGER,
            days_to_first_activity   INTEGER,
            engagement_health        VARCHAR,
            is_stalled               BOOLEAN,
            created_at               TIMESTAMP
        )
        """
    )
    execute_sql("ALTER TABLE rpt_deal_last_activity ADD COLUMN IF NOT EXISTS is_stalled BOOLEAN")
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_forecast_summary (
            pipeline                 VARCHAR,
            deal_owner               VARCHAR,
            open_deals               INTEGER,
            raw_pipeline_value       DOUBLE,
            probability_weighted_value DOUBLE,
            won_ytd                  DOUBLE,
            snapshot_date            DATE,
            created_at               TIMESTAMP
        )
        """
    )
    # rep_forecast_value dropped: it summed hs_forecast_amount, which in this
    # HubSpot export equals the raw amount — a redundant copy of raw_pipeline_value,
    # not a forecast. Drop from pre-existing tables so the positional INSERT matches.
    execute_sql(
        "ALTER TABLE rpt_forecast_summary DROP COLUMN IF EXISTS rep_forecast_value"
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_pipeline_delta (
            pipeline             VARCHAR,
            stage_name           VARCHAR,
            deals_today          INTEGER,
            deals_7d_ago         INTEGER,
            deal_count_delta_7d  INTEGER,
            amount_today         DOUBLE,
            amount_7d_ago        DOUBLE,
            amount_delta_7d      DOUBLE,
            amount_delta_pct     DOUBLE,
            computed_at          TIMESTAMP
        )
        """
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_company_deal_profile (
            deal_id              VARCHAR,
            dealname             VARCHAR,
            pipeline             VARCHAR,
            dealstage_name       VARCHAR,
            amount               DOUBLE,
            deal_owner           VARCHAR,
            is_won               BOOLEAN,
            is_lost              BOOLEAN,
            company_name         VARCHAR,
            industry             VARCHAR,
            country              VARCHAR,
            country_raw          VARCHAR,
            geography_basis      VARCHAR,
            geography_status     VARCHAR,
            city                 VARCHAR,
            numberofemployees    INTEGER,
            annualrevenue        DOUBLE,
            company_size_segment VARCHAR,
            revenue_tier         VARCHAR,
            created_at           TIMESTAMP
        )
        """
    )
    execute_sql("ALTER TABLE rpt_company_deal_profile ADD COLUMN IF NOT EXISTS country_raw VARCHAR")
    execute_sql("ALTER TABLE rpt_company_deal_profile ADD COLUMN IF NOT EXISTS geography_basis VARCHAR")
    execute_sql("ALTER TABLE rpt_company_deal_profile ADD COLUMN IF NOT EXISTS geography_status VARCHAR")
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_source_attribution (
            pipeline             VARCHAR,
            source_channel       VARCHAR,
            channel              VARCHAR,
            first_touch_campaign VARCHAR,
            total_deals          INTEGER,
            won_deals            INTEGER,
            open_deals           INTEGER,
            stalled_deals        INTEGER,
            total_pipeline_value DOUBLE,
            won_value            DOUBLE,
            win_rate_pct         DOUBLE,
            avg_won_deal_size    DOUBLE,
            created_at           TIMESTAMP
        )
        """
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS activity_deal_attribution (
            activity_type          VARCHAR NOT NULL,
            activity_id            VARCHAR NOT NULL,
            deal_id                VARCHAR,
            attribution_method     VARCHAR NOT NULL,
            attribution_confidence VARCHAR NOT NULL,
            candidate_deal_count   INTEGER NOT NULL,
            computed_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (activity_type, activity_id)
        )
        """
    )
    execute_sql("ALTER TABLE activities ADD COLUMN IF NOT EXISTS activity_updated_at TIMESTAMP")
    execute_sql("ALTER TABLE activities ADD COLUMN IF NOT EXISTS archived BOOLEAN")
    execute_sql("ALTER TABLE activities ADD COLUMN IF NOT EXISTS ingested_at TIMESTAMP")
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_activity_data_quality (
            total_activities          INTEGER,
            created_at_coverage_pct   DOUBLE,
            updated_at_coverage_pct   DOUBLE,
            direct_activities         INTEGER,
            inferred_activities       INTEGER,
            ambiguous_activities      INTEGER,
            unlinked_activities       INTEGER,
            deal_attribution_pct      DOUBLE,
            email_activities          INTEGER,
            meetings_past_start       INTEGER,
            meetings_with_outcome     INTEGER,
            meeting_outcome_coverage_pct DOUBLE,
            future_event_records      INTEGER,
            computed_at               TIMESTAMP
        )
        """
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_deal_weekly_review (
            snapshot_date             DATE,
            deal_id                   VARCHAR,
            dealname                  VARCHAR,
            pipeline                  VARCHAR,
            dealstage_name            VARCHAR,
            deal_owner                VARCHAR,
            country                   VARCHAR,
            country_raw               VARCHAR,
            geography_basis           VARCHAR,
            geography_status          VARCHAR,
            amount                    DOUBLE,
            amount_usd                DOUBLE,
            probability               DOUBLE,
            close_date                DATE,
            is_close_date_overdue     BOOLEAN,
            meetings_7d               INTEGER,
            meeting_booked_7d         BOOLEAN,
            activities_7d             INTEGER,
            calls_7d                  INTEGER,
            emails_7d                 INTEGER,
            notes_7d                  INTEGER,
            last_activity_date        TIMESTAMP,
            days_since_last_activity  INTEGER,
            last_activity_type        VARCHAR,
            engagement_health         VARCHAR,
            stage_moved_7d            BOOLEAN,
            last_stage_move           VARCHAR,
            last_stage_move_direction VARCHAR,
            fields_complete           INTEGER,
            fields_total              INTEGER,
            data_completeness_pct     DOUBLE,
            missing_fields            VARCHAR,
            priority_score            DOUBLE,
            priority_rank             INTEGER,
            attention_reason          VARCHAR,
            created_at                TIMESTAMP
        )
        """
    )
    execute_sql("ALTER TABLE rpt_deal_weekly_review ADD COLUMN IF NOT EXISTS country VARCHAR")
    execute_sql("ALTER TABLE rpt_deal_weekly_review ADD COLUMN IF NOT EXISTS country_raw VARCHAR")
    execute_sql("ALTER TABLE rpt_deal_weekly_review ADD COLUMN IF NOT EXISTS geography_basis VARCHAR")
    execute_sql("ALTER TABLE rpt_deal_weekly_review ADD COLUMN IF NOT EXISTS geography_status VARCHAR")
    execute_sql("ALTER TABLE rpt_deal_weekly_review ADD COLUMN IF NOT EXISTS probability DOUBLE")
    execute_sql("ALTER TABLE rpt_deal_weekly_review ADD COLUMN IF NOT EXISTS close_date DATE")
    execute_sql(
        "ALTER TABLE rpt_deal_weekly_review "
        "ADD COLUMN IF NOT EXISTS is_close_date_overdue BOOLEAN"
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_calendar (
            week_start     DATE,
            week_end       DATE,
            report_start   DATE,
            report_end     DATE,
            iso_week       VARCHAR,
            is_partial     BOOLEAN,
            computed_at    TIMESTAMP
        )
        """
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_stage_changes (
            week_start              DATE,
            changed_at              TIMESTAMP,
            deal_id                 VARCHAR,
            dealname                VARCHAR,
            pipeline                VARCHAR,
            deal_owner              VARCHAR,
            from_stage_name         VARCHAR,
            to_stage_name           VARCHAR,
            direction               VARCHAR,
            amount_at_change_usd    DOUBLE,
            current_amount_usd      DOUBLE,
            country                 VARCHAR,
            country_raw             VARCHAR,
            city                    VARCHAR,
            geography_basis         VARCHAR,
            geography_status        VARCHAR,
            reason_status           VARCHAR,
            context_activity_type   VARCHAR,
            context_activity_at     TIMESTAMP,
            context_activity_subject VARCHAR,
            is_bulk_change_week     BOOLEAN,
            computed_at             TIMESTAMP
        )
        """
    )
    execute_sql("ALTER TABLE rpt_weekly_stage_changes ADD COLUMN IF NOT EXISTS country_raw VARCHAR")
    execute_sql("ALTER TABLE rpt_weekly_stage_changes ADD COLUMN IF NOT EXISTS geography_status VARCHAR")
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_deal_activity (
            week_start          DATE,
            deal_id             VARCHAR,
            dealname            VARCHAR,
            pipeline            VARCHAR,
            deal_owner          VARCHAR,
            country             VARCHAR,
            country_raw         VARCHAR,
            geography_basis     VARCHAR,
            geography_status    VARCHAR,
            association_status  VARCHAR,
            calls_logged        INTEGER,
            emails_logged       INTEGER,
            notes_logged        INTEGER,
            tasks_logged        INTEGER,
            meetings_booked     INTEGER,
            meetings_scheduled  INTEGER,
            meetings_completed  INTEGER,
            activities_logged   INTEGER,
            computed_at         TIMESTAMP
        )
        """
    )
    execute_sql("ALTER TABLE rpt_weekly_deal_activity ADD COLUMN IF NOT EXISTS country_raw VARCHAR")
    execute_sql("ALTER TABLE rpt_weekly_deal_activity ADD COLUMN IF NOT EXISTS geography_basis VARCHAR")
    execute_sql("ALTER TABLE rpt_weekly_deal_activity ADD COLUMN IF NOT EXISTS geography_status VARCHAR")
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_management_summary (
            week_start          DATE,
            week_end            DATE,
            report_start        DATE,
            report_end          DATE,
            iso_week            VARCHAR,
            is_partial          BOOLEAN,
            pipeline            VARCHAR,
            stage_changes       INTEGER,
            deals_changed       INTEGER,
            changed_value_usd   DOUBLE,
            forward_moves       INTEGER,
            backward_moves      INTEGER,
            stalled_moves       INTEGER,
            terminal_moves      INTEGER,
            activities_logged   INTEGER,
            linked_activities   INTEGER,
            deals_touched       INTEGER,
            calls_logged        INTEGER,
            emails_logged       INTEGER,
            notes_logged        INTEGER,
            tasks_logged        INTEGER,
            meetings_booked     INTEGER,
            meetings_scheduled  INTEGER,
            meetings_completed  INTEGER,
            linkage_coverage_pct DOUBLE,
            is_bulk_change_week BOOLEAN,
            computed_at         TIMESTAMP
        )
        """
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_country_summary (
            week_start           DATE,
            week_end             DATE,
            report_start         DATE,
            report_end           DATE,
            iso_week             VARCHAR,
            is_partial           BOOLEAN,
            pipeline             VARCHAR,
            country              VARCHAR,
            stage_changes        INTEGER,
            deals_changed        INTEGER,
            changed_value_usd    DOUBLE,
            forward_moves        INTEGER,
            backward_moves       INTEGER,
            stalled_moves        INTEGER,
            terminal_moves       INTEGER,
            activities_logged    INTEGER,
            linked_activities    INTEGER,
            deals_touched        INTEGER,
            calls_logged         INTEGER,
            emails_logged        INTEGER,
            notes_logged         INTEGER,
            tasks_logged         INTEGER,
            meetings_booked      INTEGER,
            meetings_scheduled   INTEGER,
            meetings_completed   INTEGER,
            linkage_coverage_pct DOUBLE,
            is_bulk_change_week  BOOLEAN,
            computed_at          TIMESTAMP
        )
        """
    )
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_deal_movement_summary (
            week_start                    DATE,
            deal_id                       VARCHAR,
            dealname                      VARCHAR,
            pipeline                      VARCHAR,
            deal_owner                    VARCHAR,
            country                       VARCHAR,
            country_raw                   VARCHAR,
            geography_basis               VARCHAR,
            geography_status              VARCHAR,
            current_stage                 VARCHAR,
            current_amount_usd            DOUBLE,
            week_opening_stage             VARCHAR,
            week_ending_stage              VARCHAR,
            stage_path_in_week             VARCHAR,
            movement_count                 INTEGER,
            direction_summary              VARCHAR,
            last_transition_at              TIMESTAMP,
            last_direction                  VARCHAR,
            last_amount_at_change_usd        DOUBLE,
            historical_value_status          VARCHAR,
            stage_path_2026_through_today    VARCHAR,
            current_value_rank_in_week       INTEGER,
            is_bulk_change_week              BOOLEAN,
            computed_at                      TIMESTAMP
        )
        """
    )
    # Weekly periodic-snapshot fact. close_date / amount / probability / owner are
    # mutable deal fields with NO history anywhere, so this is the ONLY record of
    # what a deal looked like in a prior week — the enabler for true week-over-week
    # slip and rank-change signals. Appended per ISO week (idempotent per week_start,
    # NOT per snapshot_date): re-runs in the same week overwrite the current week's
    # rows; closed weeks stay frozen. History accrues going forward only.
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS fact_deal_weekly_snapshot (
            week_start          DATE,
            deal_id             VARCHAR,
            snapshot_at         TIMESTAMP,
            deal_owner          VARCHAR,
            pipeline            VARCHAR,
            dealstage_name      VARCHAR,
            stage_id            VARCHAR,
            close_date          DATE,
            amount_usd          DOUBLE,
            probability         DOUBLE,
            weighted_amount     DOUBLE,
            country             VARCHAR
        )
        """
    )
    # Composite weekly rep leaderboard. Each component is percentile-ranked 0-100
    # across reps within a week (robust to currency-quarantine NULLs and single-whale
    # distortion), then weighted (see LEADERBOARD_WEIGHTS). win_rate uses a small-
    # sample guard: <3 closed deals in the week -> shrunk to that week's team median,
    # flagged low_volume.
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_rep_leaderboard (
            week_start              DATE,
            deal_owner              VARCHAR,
            bookings_won_usd        DOUBLE,
            deals_won               INTEGER,
            pipeline_created_usd    DOUBLE,
            deals_created           INTEGER,
            forward_moves           INTEGER,
            backward_moves          INTEGER,
            net_progressions        INTEGER,
            deals_closed            INTEGER,
            deals_lost              INTEGER,
            win_rate                DOUBLE,
            low_volume              BOOLEAN,
            pct_bookings            DOUBLE,
            pct_pipeline_created    DOUBLE,
            pct_net_progressions    DOUBLE,
            pct_win_rate            DOUBLE,
            composite_score         DOUBLE,
            rank_in_week            INTEGER,
            computed_at             TIMESTAMP
        )
        """
    )
    # Week-over-week close-date slippage, derived from fact_deal_weekly_snapshot.
    # A deal slips when this week's snapshot close_date is LATER than the prior
    # week's. Requires >= 2 weekly snapshots; empty until history accrues (the
    # report shows the existing overdue flag, labelled overdue, in the meantime).
    execute_sql(
        """
        CREATE TABLE IF NOT EXISTS rpt_weekly_slippage (
            week_start          DATE,
            deal_id             VARCHAR,
            dealname            VARCHAR,
            pipeline            VARCHAR,
            deal_owner          VARCHAR,
            prev_close_date     DATE,
            close_date          DATE,
            days_slipped        INTEGER,
            out_of_quarter      BOOLEAN,
            amount_usd          DOUBLE,
            weighted_amount     DOUBLE,
            country             VARCHAR,
            computed_at         TIMESTAMP
        )
        """
    )


def build_deal_stage_aging():
    """Append today's open-deal stage-aging snapshot."""
    _ensure_tables()
    today = _today()
    execute_sql(f"DELETE FROM rpt_deal_stage_aging WHERE snapshot_date = '{today}'")

    execute_sql(f"""
        INSERT INTO rpt_deal_stage_aging (
            snapshot_date, deal_id, dealname, pipeline, dealstage_name, deal_owner,
            amount, days_in_current_stage, days_since_created, aging_bucket,
            is_stale, is_slipped, created_at
        )
        WITH aging AS (
            SELECT
                id AS deal_id,
                dealname,
                pipeline,
                dealstage_name,
                deal_owner,
                amount_usd AS amount,  -- currency-quarantined (foundations.md §8)
                -- true days in the CURRENT stage from deal_stage_history
                -- (entered_at of the still-open residency); fall back to the
                -- hs_lastmodifieddate proxy only when a deal has no history row.
                (CURRENT_DATE - COALESCE(
                    (SELECT MAX(h.entered_at)::DATE FROM deal_stage_history h
                      WHERE h.deal_id = deals.id AND h.exited_at IS NULL),
                    hs_lastmodifieddate::DATE))::INTEGER
                    AS days_in_current_stage,
                CASE WHEN createdate IS NOT NULL
                     THEN (CURRENT_DATE - createdate::DATE)::INTEGER END
                    AS days_since_created,
                closedate::DATE AS close_dt
            FROM ({DEALS_CLS}) deals
            WHERE pipeline IS NOT NULL
              -- actively-progressing open deals only; stalled deals (ghosted /
              -- on-hold / awaiting) are a distinct lifecycle state owned by the
              -- velocity / intervention reporting, and inflate stage-aging if
              -- mixed in here. Excluded on purpose.
              AND cls_open
        )
        SELECT
            '{today}'::DATE AS snapshot_date,
            deal_id, dealname, pipeline, dealstage_name, deal_owner, amount,
            days_in_current_stage,
            days_since_created,
            CASE
                WHEN days_in_current_stage IS NULL THEN 'Unknown'
                WHEN days_in_current_stage <= 7    THEN '0-7 days'
                WHEN days_in_current_stage <= 14   THEN '8-14 days'
                WHEN days_in_current_stage <= 30   THEN '15-30 days'
                WHEN days_in_current_stage <= 60   THEN '31-60 days'
                ELSE '60+ days'
            END AS aging_bucket,
            COALESCE(days_in_current_stage > 30, FALSE) AS is_stale,
            COALESCE(close_dt IS NOT NULL AND close_dt < CURRENT_DATE, FALSE) AS is_slipped,
            NOW() AS created_at
        FROM aging
    """)

    rows = execute_sql(
        f"SELECT COUNT(*) FROM rpt_deal_stage_aging WHERE snapshot_date = '{today}'",
        fetch=True,
    )
    print(f"  rpt_deal_stage_aging: {rows[0][0] if rows else 0} rows for {today}")


def build_deal_last_activity():
    """Append current open-deal engagement from documented customer touches."""
    _ensure_tables()
    today = _today()
    execute_sql(f"DELETE FROM rpt_deal_last_activity WHERE snapshot_date = '{today}'")

    cov = execute_sql(
        """
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE last_customer_touch_at IS NOT NULL) AS with_touch,
            ROUND(100.0 * COUNT(*) FILTER (WHERE last_customer_touch_at IS NOT NULL)
                  / NULLIF(COUNT(*), 0), 1) AS pct
        FROM rpt_deal_activity_metrics
        WHERE deal_outcome IN ('Open', 'Stalled')
        """,
        fetch=True,
    )
    if cov:
        print(f"  Documented touch: {cov[0][1]}/{cov[0][0]} open deals ({cov[0][2]}%)")

    execute_sql(f"""
        INSERT INTO rpt_deal_last_activity (
            snapshot_date, deal_id, dealname, pipeline, dealstage_name, deal_owner,
            amount, last_activity_date, days_since_last_activity, last_activity_type,
            total_activities_30d, days_to_first_activity, engagement_health,
            is_stalled, created_at
        )
        SELECT
            '{today}'::DATE AS snapshot_date,
            m.deal_id, m.dealname, m.pipeline, m.current_stage, m.deal_owner,
            m.amount_usd,
            m.last_customer_touch_at,
            m.days_since_customer_touch,
            m.last_customer_touch_type,
            m.customer_touches_30d,
            CASE WHEN m.first_customer_touch_at IS NOT NULL
                      AND m.deal_created_date IS NOT NULL
                 THEN (m.first_customer_touch_at::DATE - m.deal_created_date)::INTEGER END
                AS days_to_first_activity,
            m.engagement_health,
            m.deal_outcome = 'Stalled',
            NOW() AS created_at
        FROM rpt_deal_activity_metrics m
        WHERE m.deal_outcome IN ('Open', 'Stalled')
    """)

    rows = execute_sql(
        f"SELECT COUNT(*) FROM rpt_deal_last_activity WHERE snapshot_date = '{today}'",
        fetch=True,
    )
    print(f"  rpt_deal_last_activity: {rows[0][0] if rows else 0} rows for {today}")


def build_deal_weekly_review():
    """Append today's per-deal "top deals to care about this week" snapshot.

    Answers the weekly-review question (2026-07-22 whiteboard): for each open
    deal, did we book a meeting, move a stage, or log new data in the last 7
    days — and is the deal properly filled out? Built DIRECTLY from the raw base
    tables (deals + dim_stage + activities + deal_stage_history), not from
    DEALS_CLS or any rpt_ table, so the whole logic is one visible SQL block.

    Note the "data completeness" score is NOT BANT: HubSpot ingests no
    budget/authority/need/timeline fields (see etl/deals.py). It scores the 6
    REAL fields that exist, mirroring the DQ scorecard checks. Also: only ~16%
    of activities carry a deal_id, so meeting/activity counts are a floor.
    """
    _ensure_tables()
    today = _today()
    execute_sql(f"DELETE FROM rpt_deal_weekly_review WHERE snapshot_date = '{today}'")

    execute_sql(f"""
        INSERT INTO rpt_deal_weekly_review (
            snapshot_date, deal_id, dealname, pipeline, dealstage_name, deal_owner,
            country, country_raw, geography_basis, geography_status,
            amount, amount_usd, probability, close_date, is_close_date_overdue,
            meetings_7d, meeting_booked_7d, activities_7d, calls_7d, emails_7d, notes_7d,
            last_activity_date, days_since_last_activity, last_activity_type, engagement_health,
            stage_moved_7d, last_stage_move, last_stage_move_direction,
            fields_complete, fields_total, data_completeness_pct, missing_fields,
            priority_score, priority_rank, attention_reason, created_at
        )
        WITH base AS (                        -- current open/stalled deals + governed geography
            SELECT
                d.id, d.dealname, d.pipeline, d.dealstage_name, d.deal_owner,
                COALESCE(g.country, 'Unknown')                                AS country,
                g.country_raw,
                COALESCE(g.geography_basis, 'Unavailable')                    AS geography_basis,
                COALESCE(g.geography_status, 'No geography record')           AS geography_status,
                TRY_CAST(d.amount AS DOUBLE)                                   AS amount,
                -- currency-quarantined: non-USD face value -> NULL so it can't
                -- masquerade as USD in the value ranking (foundations.md §8).
                CASE WHEN d.deal_currency IS NULL OR UPPER(TRIM(d.deal_currency)) = 'USD'
                     THEN TRY_CAST(d.amount AS DOUBLE) END                     AS amount_usd,
                d.closedate, d.probability, g.company_id,
                d.deal_currency
            FROM deals d
            LEFT JOIN dim_stage s ON d.dealstage = s.stage_id     -- stage_id ONLY (canonical)
            LEFT JOIN dim_deal_geography g ON g.deal_id = d.id
            WHERE d.pipeline IS NOT NULL
              AND (COALESCE(s.is_open, FALSE) OR COALESCE(s.is_stalled, FALSE))
        ),
        act AS (                             -- created records + documented customer touch
            SELECT
                deal_id,
                last_customer_touch_at AS last_activity_date,
                activity_records_7d AS activities_7d,
                meetings_booked_7d AS meetings_7d,
                calls_logged_7d AS calls_7d,
                emails_logged_7d AS emails_7d,
                notes_logged_7d AS notes_7d,
                last_customer_touch_type AS last_activity_type,
                days_since_customer_touch AS days_since_last_activity,
                engagement_health
            FROM rpt_deal_activity_metrics
        ),
        moves AS (                           -- most-recent real stage move in last 7 days
            SELECT DISTINCT ON (deal_id)
                deal_id, from_stage_name, to_stage_name, direction AS last_stage_move_direction
            FROM deal_stage_history
            WHERE entered_at >= NOW() - INTERVAL '7 days'
              AND direction IN ('FORWARD', 'BACKWARD', 'STALLED', 'TERMINAL')   -- exclude INITIAL
            ORDER BY deal_id, entered_at DESC
        ),
        scored AS (
            SELECT
                b.*,
                COALESCE(a.activities_7d, 0) AS activities_7d,
                COALESCE(a.meetings_7d, 0)   AS meetings_7d,
                COALESCE(a.calls_7d, 0)      AS calls_7d,
                COALESCE(a.emails_7d, 0)     AS emails_7d,
                COALESCE(a.notes_7d, 0)      AS notes_7d,
                a.last_activity_date,
                a.last_activity_type,
                (m.deal_id IS NOT NULL)                                        AS stage_moved_7d,
                CASE WHEN m.deal_id IS NOT NULL
                     THEN m.from_stage_name || ' → ' || m.to_stage_name END    AS last_stage_move,
                m.last_stage_move_direction,
                a.days_since_last_activity,
                a.engagement_health,
                -- data-completeness proxy: 6 REAL fields (mirrors DQ scorecard checks)
                ( (b.amount IS NOT NULL AND b.amount > 0)::INT
                + (b.closedate IS NOT NULL)::INT
                + (TRY_CAST(b.probability AS DOUBLE) IS NOT NULL)::INT
                + (b.deal_owner   IS NOT NULL AND TRIM(b.deal_owner)   <> '')::INT
                + (b.company_id   IS NOT NULL AND TRIM(b.company_id)   <> '')::INT
                + (b.deal_currency IS NOT NULL AND TRIM(b.deal_currency) <> '')::INT
                )                                                              AS fields_complete,
                CONCAT_WS(', ',
                    CASE WHEN NOT (b.amount IS NOT NULL AND b.amount > 0)        THEN 'amount'      END,
                    CASE WHEN b.closedate IS NULL                               THEN 'close_date'  END,
                    CASE WHEN TRY_CAST(b.probability AS DOUBLE) IS NULL         THEN 'probability' END,
                    CASE WHEN b.deal_owner   IS NULL OR TRIM(b.deal_owner)   = '' THEN 'owner'     END,
                    CASE WHEN b.company_id   IS NULL OR TRIM(b.company_id)   = '' THEN 'company'   END,
                    CASE WHEN b.deal_currency IS NULL OR TRIM(b.deal_currency) = '' THEN 'currency' END
                )                                                              AS missing_fields
            FROM base b
            LEFT JOIN act       a  ON b.id = a.deal_id
            LEFT JOIN moves     m  ON b.id = m.deal_id
        ),
        ranked AS (
            SELECT
                s.*,
                PERCENT_RANK() OVER (ORDER BY COALESCE(s.amount_usd, 0))       AS value_pct,
                LEAST(1.0,
                      0.4 * (s.meetings_7d > 0)::INT
                    + 0.3 * (s.stage_moved_7d)::INT
                    + 0.2 * (s.activities_7d > 0)::INT
                    + 0.2 * (s.engagement_health = 'GOING COLD')::INT
                )                                                              AS momentum
            FROM scored s
        )
        SELECT
            '{today}'::DATE AS snapshot_date,
            id AS deal_id, dealname, pipeline, dealstage_name, deal_owner,
            country, country_raw, geography_basis, geography_status,
            amount, amount_usd, TRY_CAST(probability AS DOUBLE),
            TRY_CAST(closedate AS DATE),
            COALESCE(TRY_CAST(closedate AS DATE) < CURRENT_DATE, FALSE),
            meetings_7d, (meetings_7d > 0) AS meeting_booked_7d,
            activities_7d, calls_7d, emails_7d, notes_7d,
            last_activity_date, days_since_last_activity, last_activity_type, engagement_health,
            stage_moved_7d, last_stage_move, last_stage_move_direction,
            fields_complete, 6 AS fields_total,
            ROUND(100.0 * fields_complete / 6, 0)                             AS data_completeness_pct,
            NULLIF(missing_fields, '')                                       AS missing_fields,
            ROUND(100 * (0.6 * value_pct + 0.4 * momentum), 1)               AS priority_score,
            ROW_NUMBER() OVER (
                ORDER BY (0.6 * value_pct + 0.4 * momentum) DESC,
                         amount_usd DESC NULLS LAST
            )                                                                AS priority_rank,
            CASE
                WHEN meetings_7d > 0 AND stage_moved_7d                      THEN 'Meeting booked + stage moved'
                WHEN meetings_7d > 0                                         THEN 'Meeting booked this week'
                WHEN stage_moved_7d                                          THEN 'Stage moved: ' || last_stage_move
                WHEN engagement_health = 'GOING COLD' AND COALESCE(amount_usd, 0) > 0
                     THEN 'Big deal going cold (' || days_since_last_activity || 'd)'
                WHEN activities_7d > 0                                       THEN 'New activity logged'
                ELSE 'No movement this week'
            END                                                              AS attention_reason,
            NOW() AS created_at
        FROM ranked
    """)

    rows = execute_sql(
        f"SELECT COUNT(*) FROM rpt_deal_weekly_review WHERE snapshot_date = '{today}'",
        fetch=True,
    )
    print(f"  rpt_deal_weekly_review: {rows[0][0] if rows else 0} rows for {today}")


def build_weekly_calendar():
    """Materialize every ISO week intersecting 2026 through the report cutoff."""
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_calendar")
    execute_sql("""
        INSERT INTO rpt_weekly_calendar
        WITH bounds AS (
            SELECT
                DATE '2026-01-01' AS year_start,
                LEAST(CURRENT_DATE, DATE '2026-12-31') AS cutoff_date
        ),
        weeks AS (
            SELECT gs::DATE AS week_start, b.year_start, b.cutoff_date
            FROM bounds b,
            generate_series(
                DATE_TRUNC('week', b.year_start)::DATE,
                DATE_TRUNC('week', b.cutoff_date)::DATE,
                INTERVAL '7 days'
            ) AS t(gs)
        )
        SELECT
            week_start,
            week_start + 6 AS week_end,
            GREATEST(week_start, year_start) AS report_start,
            LEAST(week_start + 6, cutoff_date) AS report_end,
            STRFTIME(week_start + 3, '%G-W%V') AS iso_week,
            LEAST(week_start + 6, cutoff_date) < week_start + 6 AS is_partial,
            NOW() AS computed_at
        FROM weeks
        ORDER BY week_start
    """)


def build_weekly_stage_changes():
    """Materialize actual 2026 transitions, current geography, and prior context."""
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_stage_changes")
    execute_sql("""
        INSERT INTO rpt_weekly_stage_changes (
            week_start, changed_at, deal_id, dealname, pipeline, deal_owner,
            from_stage_name, to_stage_name, direction, amount_at_change_usd,
            current_amount_usd, country, country_raw, city, geography_basis,
            geography_status, reason_status, context_activity_type,
            context_activity_at, context_activity_subject, is_bulk_change_week,
            computed_at
        )
        WITH attributed_activity AS (
            SELECT
                a.*,
                CASE WHEN ad.activity_id IS NOT NULL THEN ad.deal_id ELSE a.deal_id END
                    AS attributed_deal_id
            FROM activities a
            LEFT JOIN activity_deal_attribution ad
              ON ad.activity_type = a.activity_type AND ad.activity_id = a.id
            WHERE NOT COALESCE(a.archived, FALSE)
        ),
        moves AS (
            SELECT
                DATE_TRUNC('week', h.entered_at)::DATE AS week_start,
                h.entered_at AS changed_at,
                h.deal_id,
                COALESCE(h.dealname, d.dealname) AS dealname,
                h.pipeline,
                d.deal_owner,
                h.from_stage_name,
                h.to_stage_name,
                h.direction,
                h.amount_at_change_usd,
                CASE WHEN d.deal_currency IS NULL OR UPPER(TRIM(d.deal_currency)) = 'USD'
                     THEN TRY_CAST(d.amount AS DOUBLE) END AS current_amount_usd,
                g.company_id,
                COALESCE(g.country, 'Unknown') AS country,
                g.country_raw,
                COALESCE(g.geography_basis, 'Unavailable') AS geography_basis,
                COALESCE(g.geography_status, 'No geography record') AS geography_status
            FROM deal_stage_history h
            JOIN deals d ON d.id = h.deal_id
            LEFT JOIN dim_deal_geography g ON g.deal_id = h.deal_id
            WHERE h.direction <> 'INITIAL'
              AND h.entered_at >= TIMESTAMP '2026-01-01 00:00:00'
              AND h.entered_at <= LEAST(CURRENT_TIMESTAMP, TIMESTAMP '2026-12-31 23:59:59')
        ),
        context_ranked AS (
            SELECT
                m.*,
                a.activity_type AS context_activity_type,
                a.hs_timestamp AS context_activity_at,
                a.subject AS context_activity_subject,
                ROW_NUMBER() OVER (
                    PARTITION BY m.deal_id, m.changed_at
                    ORDER BY a.hs_timestamp DESC NULLS LAST, a.id DESC
                ) AS context_rank
            FROM moves m
            LEFT JOIN attributed_activity a
              ON a.attributed_deal_id = m.deal_id
             AND a.hs_timestamp BETWEEN m.changed_at - INTERVAL '7 days' AND m.changed_at
        ),
        week_counts AS (
            SELECT week_start, COUNT(*) AS change_count
            FROM moves
            GROUP BY week_start
        ),
        threshold AS (
            SELECT MEDIAN(change_count) AS median_changes
            FROM week_counts
        )
        SELECT
            r.week_start, r.changed_at, r.deal_id, r.dealname, r.pipeline,
            r.deal_owner, r.from_stage_name, r.to_stage_name, r.direction,
            r.amount_at_change_usd, r.current_amount_usd,
            r.country, r.country_raw,
            COALESCE(NULLIF(TRIM(c.city), ''), 'Unknown') AS city,
            r.geography_basis, r.geography_status,
            'Reason not captured' AS reason_status,
            r.context_activity_type, r.context_activity_at, r.context_activity_subject,
            wc.change_count >= GREATEST(25, 3 * t.median_changes) AS is_bulk_change_week,
            NOW() AS computed_at
        FROM context_ranked r
        JOIN week_counts wc USING (week_start)
        CROSS JOIN threshold t
        LEFT JOIN companies c ON c.id = r.company_id
        WHERE r.context_rank = 1
    """)


def build_weekly_deal_activity():
    """Materialize activity creation and meeting-event metrics by deal/week."""
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_deal_activity")
    execute_sql("""
        INSERT INTO rpt_weekly_deal_activity (
            week_start, deal_id, dealname, pipeline, deal_owner, country,
            country_raw, geography_basis, geography_status, association_status,
            calls_logged, emails_logged, notes_logged, tasks_logged,
            meetings_booked, meetings_scheduled, meetings_completed,
            activities_logged, computed_at
        )
        WITH attributed AS (
            SELECT
                a.*,
                CASE WHEN ad.activity_id IS NOT NULL THEN ad.deal_id ELSE a.deal_id END
                    AS attributed_deal_id,
                CASE
                    WHEN ad.attribution_method = 'DIRECT' THEN 'Direct'
                    WHEN ad.attribution_method IN ('COMPANY_SINGLE', 'CONTACT_COMPANY_SINGLE')
                        THEN 'Inferred'
                    WHEN ad.attribution_method LIKE 'AMBIGUOUS%' THEN 'Ambiguous'
                    WHEN ad.attribution_method = 'UNLINKED' THEN 'Unlinked'
                    WHEN a.deal_id IS NOT NULL THEN 'Direct'
                    ELSE 'Unlinked'
                END AS association_status
            FROM activities a
            LEFT JOIN activity_deal_attribution ad
              ON ad.activity_type = a.activity_type AND ad.activity_id = a.id
            WHERE NOT COALESCE(a.archived, FALSE)
        ),
        classified AS (
            SELECT *,
                CASE
                    WHEN attributed_deal_id IS NOT NULL THEN attributed_deal_id
                    WHEN association_status = 'Ambiguous' THEN '__ambiguous__'
                    ELSE '__unlinked__'
                END AS deal_key
            FROM attributed
        ),
        logged AS (
            SELECT
                DATE_TRUNC('week', activity_created_at)::DATE AS week_start,
                deal_key, association_status,
                COUNT(*) FILTER (WHERE activity_type = 'calls') AS calls_logged,
                COUNT(*) FILTER (WHERE activity_type = 'emails') AS emails_logged,
                COUNT(*) FILTER (WHERE activity_type = 'notes') AS notes_logged,
                COUNT(*) FILTER (WHERE activity_type = 'tasks') AS tasks_logged,
                COUNT(*) FILTER (WHERE activity_type = 'meetings') AS meetings_booked,
                COUNT(*) AS activities_logged
            FROM classified
            WHERE activity_created_at >= TIMESTAMP '2026-01-01 00:00:00'
              AND activity_created_at <= LEAST(CURRENT_TIMESTAMP, TIMESTAMP '2026-12-31 23:59:59')
            GROUP BY week_start, deal_key, association_status
        ),
        meeting_events AS (
            SELECT
                DATE_TRUNC('week', meeting_start)::DATE AS week_start,
                deal_key, association_status,
                COUNT(*) FILTER (WHERE COALESCE(UPPER(outcome), '') NOT IN ('CANCELED', 'RESCHEDULED'))
                    AS meetings_scheduled,
                COUNT(*) FILTER (WHERE UPPER(outcome) = 'COMPLETED')
                    AS meetings_completed
            FROM classified
            WHERE activity_type = 'meetings'
              AND meeting_start >= TIMESTAMP '2026-01-01 00:00:00'
              AND meeting_start <= LEAST(CURRENT_TIMESTAMP, TIMESTAMP '2026-12-31 23:59:59')
            GROUP BY week_start, deal_key, association_status
        ),
        keys AS (
            SELECT week_start, deal_key, association_status FROM logged
            UNION
            SELECT week_start, deal_key, association_status FROM meeting_events
        )
        SELECT
            k.week_start,
            k.deal_key AS deal_id,
            CASE WHEN k.deal_key = '__unlinked__' THEN 'Unlinked activities'
                 WHEN k.deal_key = '__ambiguous__' THEN 'Ambiguous activities'
                 ELSE COALESCE(d.dealname, 'Unknown deal') END AS dealname,
            CASE WHEN k.deal_key IN ('__unlinked__', '__ambiguous__') THEN k.association_status
                 ELSE COALESCE(d.pipeline, 'Unknown') END AS pipeline,
            d.deal_owner,
            CASE WHEN k.deal_key IN ('__unlinked__', '__ambiguous__') THEN 'Unknown'
                 ELSE COALESCE(g.country, 'Unknown') END AS country,
            CASE WHEN k.deal_key IN ('__unlinked__', '__ambiguous__') THEN NULL
                 ELSE g.country_raw END AS country_raw,
            CASE WHEN k.deal_key IN ('__unlinked__', '__ambiguous__') THEN 'Unavailable'
                 ELSE COALESCE(g.geography_basis, 'Unavailable') END AS geography_basis,
            CASE WHEN k.deal_key = '__unlinked__' THEN 'Activity not linked to deal'
                 WHEN k.deal_key = '__ambiguous__' THEN 'Activity deal attribution ambiguous'
                 ELSE COALESCE(g.geography_status, 'No geography record') END
                AS geography_status,
            k.association_status,
            COALESCE(l.calls_logged, 0), COALESCE(l.emails_logged, 0),
            COALESCE(l.notes_logged, 0), COALESCE(l.tasks_logged, 0),
            COALESCE(l.meetings_booked, 0),
            COALESCE(me.meetings_scheduled, 0), COALESCE(me.meetings_completed, 0),
            COALESCE(l.activities_logged, 0),
            NOW()
        FROM keys k
        LEFT JOIN logged l USING (week_start, deal_key, association_status)
        LEFT JOIN meeting_events me USING (week_start, deal_key, association_status)
        LEFT JOIN deals d ON d.id = k.deal_key
        LEFT JOIN dim_deal_geography g ON g.deal_id = d.id
    """)


def build_weekly_deal_movement_summary():
    """Summarize each moved deal/week while retaining an auditable event table."""
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_deal_movement_summary")
    execute_sql(
        """
        INSERT INTO rpt_weekly_deal_movement_summary
        WITH weekly AS (
            SELECT
                week_start,
                deal_id,
                ARG_MIN(dealname, changed_at) AS dealname,
                ARG_MIN(pipeline, changed_at) AS pipeline,
                ARG_MIN(deal_owner, changed_at) AS deal_owner,
                ARG_MIN(country, changed_at) AS country,
                ARG_MIN(country_raw, changed_at) AS country_raw,
                ARG_MIN(geography_basis, changed_at) AS geography_basis,
                ARG_MIN(geography_status, changed_at) AS geography_status,
                ARG_MIN(from_stage_name, changed_at) AS week_opening_stage,
                ARG_MAX(to_stage_name, changed_at) AS week_ending_stage,
                CONCAT(
                    COALESCE(ARG_MIN(from_stage_name, changed_at), 'Unknown'),
                    ' → ',
                    STRING_AGG(to_stage_name, ' → ' ORDER BY changed_at, to_stage_name)
                ) AS stage_path_in_week,
                COUNT(*) AS movement_count,
                STRING_AGG(direction, ', ' ORDER BY changed_at, direction)
                    AS direction_summary,
                MAX(changed_at) AS last_transition_at,
                ARG_MAX(direction, changed_at) AS last_direction,
                FIRST(amount_at_change_usd ORDER BY changed_at DESC, to_stage_name DESC)
                    AS last_amount_at_change_usd,
                ARG_MAX(current_amount_usd, changed_at) AS current_amount_usd,
                BOOL_OR(is_bulk_change_week) AS is_bulk_change_week
            FROM rpt_weekly_stage_changes
            GROUP BY week_start, deal_id
        ),
        ytd AS (
            SELECT
                deal_id,
                CONCAT(
                    COALESCE(ARG_MIN(from_stage_name, changed_at), 'Unknown'),
                    ' → ',
                    STRING_AGG(to_stage_name, ' → ' ORDER BY changed_at, to_stage_name)
                ) AS stage_path_2026_through_today
            FROM rpt_weekly_stage_changes
            GROUP BY deal_id
        ),
        enriched AS (
            SELECT
                w.*,
                d.dealstage_name AS current_stage,
                y.stage_path_2026_through_today
            FROM weekly w
            JOIN deals d ON d.id = w.deal_id
            LEFT JOIN ytd y ON y.deal_id = w.deal_id
        )
        SELECT
            week_start, deal_id, dealname, pipeline, deal_owner,
            country, country_raw, geography_basis, geography_status,
            current_stage, current_amount_usd,
            week_opening_stage, week_ending_stage, stage_path_in_week,
            movement_count, direction_summary, last_transition_at, last_direction,
            last_amount_at_change_usd,
            CASE WHEN last_amount_at_change_usd IS NULL
                 THEN 'Historical amount unavailable'
                 ELSE 'Historical amount available' END AS historical_value_status,
            stage_path_2026_through_today,
            ROW_NUMBER() OVER (
                PARTITION BY week_start
                ORDER BY current_amount_usd DESC NULLS LAST, deal_id
            ) AS current_value_rank_in_week,
            is_bulk_change_week,
            NOW() AS computed_at
        FROM enriched
        """
    )


def build_activity_data_quality():
    """Publish the coverage needed to interpret activity metrics safely."""
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_activity_data_quality")
    execute_sql("""
        INSERT INTO rpt_activity_data_quality
        WITH classified AS (
            SELECT
                a.*,
                CASE
                    WHEN ad.attribution_method = 'DIRECT' THEN 'DIRECT'
                    WHEN ad.attribution_method IN ('COMPANY_SINGLE', 'CONTACT_COMPANY_SINGLE')
                        THEN 'INFERRED'
                    WHEN ad.attribution_method LIKE 'AMBIGUOUS%' THEN 'AMBIGUOUS'
                    WHEN ad.attribution_method = 'UNLINKED' THEN 'UNLINKED'
                    WHEN a.deal_id IS NOT NULL THEN 'DIRECT'
                    ELSE 'UNLINKED'
                END AS attribution_class
            FROM activities a
            LEFT JOIN activity_deal_attribution ad
              ON ad.activity_type = a.activity_type AND ad.activity_id = a.id
            WHERE NOT COALESCE(a.archived, FALSE)
        )
        SELECT
            COUNT(*),
            ROUND(100.0 * COUNT(activity_created_at) / NULLIF(COUNT(*), 0), 1),
            ROUND(100.0 * COUNT(activity_updated_at) / NULLIF(COUNT(*), 0), 1),
            COUNT(*) FILTER (WHERE attribution_class = 'DIRECT'),
            COUNT(*) FILTER (WHERE attribution_class = 'INFERRED'),
            COUNT(*) FILTER (WHERE attribution_class = 'AMBIGUOUS'),
            COUNT(*) FILTER (WHERE attribution_class = 'UNLINKED'),
            ROUND(100.0 * COUNT(*) FILTER (
                WHERE attribution_class IN ('DIRECT', 'INFERRED')
            ) / NULLIF(COUNT(*), 0), 1),
            COUNT(*) FILTER (WHERE activity_type = 'emails'),
            COUNT(*) FILTER (
                WHERE activity_type = 'meetings' AND meeting_start <= CURRENT_TIMESTAMP
            ),
            COUNT(*) FILTER (
                WHERE activity_type = 'meetings' AND meeting_start <= CURRENT_TIMESTAMP
                  AND NULLIF(TRIM(outcome), '') IS NOT NULL
            ),
            COALESCE(ROUND(100.0 * COUNT(*) FILTER (
                WHERE activity_type = 'meetings' AND meeting_start <= CURRENT_TIMESTAMP
                  AND NULLIF(TRIM(outcome), '') IS NOT NULL
            ) / NULLIF(COUNT(*) FILTER (
                WHERE activity_type = 'meetings' AND meeting_start <= CURRENT_TIMESTAMP
            ), 0), 1), 0),
            COUNT(*) FILTER (
                WHERE hs_timestamp > CURRENT_TIMESTAMP OR meeting_start > CURRENT_TIMESTAMP
            ),
            NOW()
        FROM classified
    """)


def build_weekly_country_summary():
    """Zero-filled week × observed pipeline-country reporting series."""
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_country_summary")
    execute_sql(
        """
        INSERT INTO rpt_weekly_country_summary
        WITH pipeline_country AS (
            SELECT DISTINCT d.pipeline, COALESCE(g.country, 'Unknown') AS country
            FROM deals d
            LEFT JOIN dim_deal_geography g ON g.deal_id = d.id
            WHERE d.pipeline IS NOT NULL
            UNION
            SELECT DISTINCT pipeline, country
            FROM rpt_weekly_deal_activity
            WHERE pipeline IS NOT NULL
            UNION
            SELECT DISTINCT pipeline, country
            FROM rpt_weekly_stage_changes
            WHERE pipeline IS NOT NULL
        ),
        grid AS (
            SELECT c.*, pc.pipeline, pc.country
            FROM rpt_weekly_calendar c CROSS JOIN pipeline_country pc
        ),
        movement AS (
            SELECT
                week_start, pipeline, country,
                COUNT(*) AS stage_changes,
                COUNT(DISTINCT deal_id) AS deals_changed,
                SUM(amount_at_change_usd) AS changed_value_usd,
                COUNT(*) FILTER (WHERE direction = 'FORWARD') AS forward_moves,
                COUNT(*) FILTER (WHERE direction = 'BACKWARD') AS backward_moves,
                COUNT(*) FILTER (WHERE direction = 'STALLED') AS stalled_moves,
                COUNT(*) FILTER (WHERE direction = 'TERMINAL') AS terminal_moves,
                BOOL_OR(is_bulk_change_week) AS is_bulk_change_week
            FROM rpt_weekly_stage_changes
            GROUP BY week_start, pipeline, country
        ),
        activity AS (
            SELECT
                week_start, pipeline, country,
                SUM(activities_logged) AS activities_logged,
                SUM(activities_logged) FILTER (
                    WHERE association_status IN ('Direct', 'Inferred')
                ) AS linked_activities,
                COUNT(DISTINCT deal_id) FILTER (
                    WHERE association_status IN ('Direct', 'Inferred')
                      AND activities_logged > 0
                ) AS deals_touched,
                SUM(calls_logged) AS calls_logged,
                SUM(emails_logged) AS emails_logged,
                SUM(notes_logged) AS notes_logged,
                SUM(tasks_logged) AS tasks_logged,
                SUM(meetings_booked) AS meetings_booked,
                SUM(meetings_scheduled) AS meetings_scheduled,
                SUM(meetings_completed) AS meetings_completed
            FROM rpt_weekly_deal_activity
            GROUP BY week_start, pipeline, country
        )
        SELECT
            g.week_start, g.week_end, g.report_start, g.report_end, g.iso_week,
            g.is_partial, g.pipeline, g.country,
            COALESCE(m.stage_changes, 0), COALESCE(m.deals_changed, 0),
            COALESCE(m.changed_value_usd, 0), COALESCE(m.forward_moves, 0),
            COALESCE(m.backward_moves, 0), COALESCE(m.stalled_moves, 0),
            COALESCE(m.terminal_moves, 0),
            COALESCE(a.activities_logged, 0), COALESCE(a.linked_activities, 0),
            COALESCE(a.deals_touched, 0), COALESCE(a.calls_logged, 0),
            COALESCE(a.emails_logged, 0), COALESCE(a.notes_logged, 0),
            COALESCE(a.tasks_logged, 0), COALESCE(a.meetings_booked, 0),
            COALESCE(a.meetings_scheduled, 0), COALESCE(a.meetings_completed, 0),
            COALESCE(ROUND(100.0 * a.linked_activities
                           / NULLIF(a.activities_logged, 0), 1), 0),
            COALESCE(m.is_bulk_change_week, FALSE),
            NOW()
        FROM grid g
        LEFT JOIN movement m USING (week_start, pipeline, country)
        LEFT JOIN activity a USING (week_start, pipeline, country)
        ORDER BY g.week_start, g.pipeline, g.country
        """
    )


def build_weekly_management_summary():
    """Build the zero-filled week × pipeline management series."""
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_management_summary")
    execute_sql("""
        INSERT INTO rpt_weekly_management_summary
        WITH pipelines AS (
            SELECT display_name AS pipeline FROM dim_pipeline
            UNION SELECT DISTINCT pipeline FROM deals WHERE pipeline IS NOT NULL
            UNION SELECT DISTINCT pipeline FROM rpt_weekly_deal_activity
                  WHERE pipeline IS NOT NULL
            UNION SELECT 'Unlinked'
            UNION SELECT 'Ambiguous'
        ),
        grid AS (
            SELECT c.*, p.pipeline
            FROM rpt_weekly_calendar c CROSS JOIN pipelines p
        ),
        movement AS (
            SELECT
                week_start, pipeline, COUNT(*) AS stage_changes,
                COUNT(DISTINCT deal_id) AS deals_changed,
                SUM(amount_at_change_usd) AS changed_value_usd,
                COUNT(*) FILTER (WHERE direction = 'FORWARD') AS forward_moves,
                COUNT(*) FILTER (WHERE direction = 'BACKWARD') AS backward_moves,
                COUNT(*) FILTER (WHERE direction = 'STALLED') AS stalled_moves,
                COUNT(*) FILTER (WHERE direction = 'TERMINAL') AS terminal_moves,
                BOOL_OR(is_bulk_change_week) AS is_bulk_change_week
            FROM rpt_weekly_stage_changes
            GROUP BY week_start, pipeline
        ),
        activity AS (
            SELECT
                week_start, pipeline,
                SUM(activities_logged) AS activities_logged,
                SUM(activities_logged) FILTER (
                    WHERE association_status IN ('Direct', 'Inferred')
                ) AS linked_activities,
                COUNT(DISTINCT deal_id) FILTER (
                    WHERE association_status IN ('Direct', 'Inferred')
                      AND activities_logged > 0
                ) AS deals_touched,
                SUM(calls_logged) AS calls_logged, SUM(emails_logged) AS emails_logged,
                SUM(notes_logged) AS notes_logged, SUM(tasks_logged) AS tasks_logged,
                SUM(meetings_booked) AS meetings_booked,
                SUM(meetings_scheduled) AS meetings_scheduled,
                SUM(meetings_completed) AS meetings_completed
            FROM rpt_weekly_deal_activity
            GROUP BY week_start, pipeline
        )
        SELECT
            g.week_start, g.week_end, g.report_start, g.report_end, g.iso_week,
            g.is_partial, g.pipeline,
            COALESCE(m.stage_changes, 0), COALESCE(m.deals_changed, 0),
            COALESCE(m.changed_value_usd, 0), COALESCE(m.forward_moves, 0),
            COALESCE(m.backward_moves, 0), COALESCE(m.stalled_moves, 0),
            COALESCE(m.terminal_moves, 0),
            COALESCE(a.activities_logged, 0), COALESCE(a.linked_activities, 0),
            COALESCE(a.deals_touched, 0), COALESCE(a.calls_logged, 0),
            COALESCE(a.emails_logged, 0), COALESCE(a.notes_logged, 0),
            COALESCE(a.tasks_logged, 0), COALESCE(a.meetings_booked, 0),
            COALESCE(a.meetings_scheduled, 0), COALESCE(a.meetings_completed, 0),
            COALESCE(ROUND(100.0 * a.linked_activities / NULLIF(a.activities_logged, 0), 1), 0),
            COALESCE(m.is_bulk_change_week, FALSE),
            NOW()
        FROM grid g
        LEFT JOIN movement m USING (week_start, pipeline)
        LEFT JOIN activity a USING (week_start, pipeline)
        ORDER BY g.week_start, g.pipeline
    """)


def build_deal_weekly_snapshot():
    """Append this ISO week's per-open-deal point-in-time snapshot.

    Idempotent per week_start (not snapshot_date): re-runs in the same week
    overwrite the current week's rows; closed weeks stay frozen. This is the only
    record of mutable deal fields (close_date/amount/owner) over time — the enabler
    for true week-over-week slip and rank-change signals.
    """
    _ensure_tables()
    execute_sql(
        "DELETE FROM fact_deal_weekly_snapshot "
        "WHERE week_start = DATE_TRUNC('week', CURRENT_DATE)::DATE"
    )
    execute_sql(f"""
        INSERT INTO fact_deal_weekly_snapshot (
            week_start, deal_id, snapshot_at, deal_owner, pipeline,
            dealstage_name, stage_id, close_date, amount_usd, probability,
            weighted_amount, country
        )
        SELECT
            DATE_TRUNC('week', CURRENT_DATE)::DATE AS week_start,
            d.id AS deal_id,
            NOW() AS snapshot_at,
            d.deal_owner,
            d.pipeline,
            d.dealstage_name,
            d.dealstage AS stage_id,
            TRY_CAST(d.closedate AS DATE) AS close_date,
            d.amount_usd,
            TRY_CAST(d.probability AS DOUBLE) AS probability,
            -- weighted = amount × probability (0.5 default), currency-quarantined.
            -- Same expression as build_forecast_detail / build_forecast_summary.
            d.amount_usd * COALESCE(TRY_CAST(d.probability AS DOUBLE) / 100.0, 0.5)
                AS weighted_amount,
            COALESCE(g.country, 'Unknown') AS country
        FROM ({DEALS_CLS}) d
        LEFT JOIN dim_deal_geography g ON g.deal_id = d.id
        WHERE d.pipeline IS NOT NULL
          AND (d.cls_open OR d.cls_stalled)
    """)
    rows = execute_sql(
        "SELECT COUNT(*) FROM fact_deal_weekly_snapshot "
        "WHERE week_start = DATE_TRUNC('week', CURRENT_DATE)::DATE",
        fetch=True,
    )
    print(f"  fact_deal_weekly_snapshot: {rows[0][0] if rows else 0} rows (current week)")


def build_weekly_rep_leaderboard():
    """One row per rep per ISO week: weekly-window composite performance score.

    bookings_won / pipeline_created / net_progressions are reconstructable for every
    2026 week from the immutable ledger; win_rate is per-week closed win% with a
    small-sample shrink to the team median. Each component is percentile-ranked
    across reps within the week, then blended by LEADERBOARD_WEIGHTS.
    """
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_rep_leaderboard")
    w = LEADERBOARD_WEIGHTS
    execute_sql(f"""
        INSERT INTO rpt_weekly_rep_leaderboard (
            week_start, deal_owner, bookings_won_usd, deals_won,
            pipeline_created_usd, deals_created, forward_moves, backward_moves,
            net_progressions, deals_closed, deals_lost, win_rate, low_volume,
            pct_bookings, pct_pipeline_created, pct_net_progressions, pct_win_rate,
            composite_score, rank_in_week, computed_at
        )
        WITH won_moves AS (
            SELECT
                DATE_TRUNC('week', h.entered_at)::DATE AS week_start,
                d.deal_owner,
                COUNT(*) AS deals_won,
                SUM(h.amount_at_change_usd) AS bookings_won_usd
            FROM deal_stage_history h
            JOIN deals d ON d.id = h.deal_id
            JOIN dim_stage s ON s.stage_id = h.to_stage_id
            WHERE s.is_won
              AND h.entered_at >= TIMESTAMP '2026-01-01 00:00:00'
              AND h.entered_at <= LEAST(CURRENT_TIMESTAMP, TIMESTAMP '2026-12-31 23:59:59')
            GROUP BY 1, 2
        ),
        lost_moves AS (
            SELECT
                DATE_TRUNC('week', h.entered_at)::DATE AS week_start,
                d.deal_owner,
                COUNT(*) AS deals_lost
            FROM deal_stage_history h
            JOIN deals d ON d.id = h.deal_id
            JOIN dim_stage s ON s.stage_id = h.to_stage_id
            WHERE s.is_lost
              AND h.entered_at >= TIMESTAMP '2026-01-01 00:00:00'
              AND h.entered_at <= LEAST(CURRENT_TIMESTAMP, TIMESTAMP '2026-12-31 23:59:59')
            GROUP BY 1, 2
        ),
        created AS (
            SELECT
                DATE_TRUNC('week', d.createdate)::DATE AS week_start,
                d.deal_owner,
                COUNT(*) AS deals_created,
                SUM(d.amount_usd) FILTER (WHERE d.cls_open OR d.cls_stalled)
                    AS pipeline_created_usd
            FROM ({DEALS_CLS}) d
            WHERE d.pipeline IS NOT NULL
              AND d.createdate >= TIMESTAMP '2026-01-01 00:00:00'
              AND d.createdate <= LEAST(CURRENT_TIMESTAMP, TIMESTAMP '2026-12-31 23:59:59')
            GROUP BY 1, 2
        ),
        progressions AS (
            SELECT
                week_start, deal_owner,
                COUNT(*) FILTER (WHERE direction = 'FORWARD') AS forward_moves,
                COUNT(*) FILTER (WHERE direction = 'BACKWARD') AS backward_moves
            FROM rpt_weekly_stage_changes
            WHERE deal_owner IS NOT NULL
            GROUP BY 1, 2
        ),
        owners_week AS (
            SELECT week_start, deal_owner FROM won_moves
            UNION SELECT week_start, deal_owner FROM lost_moves
            UNION SELECT week_start, deal_owner FROM created
            UNION SELECT week_start, deal_owner FROM progressions
        ),
        base AS (
            SELECT
                ow.week_start, ow.deal_owner,
                COALESCE(wm.bookings_won_usd, 0) AS bookings_won_usd,
                COALESCE(wm.deals_won, 0) AS deals_won,
                COALESCE(cr.pipeline_created_usd, 0) AS pipeline_created_usd,
                COALESCE(cr.deals_created, 0) AS deals_created,
                COALESCE(pr.forward_moves, 0) AS forward_moves,
                COALESCE(pr.backward_moves, 0) AS backward_moves,
                COALESCE(pr.forward_moves, 0) - COALESCE(pr.backward_moves, 0)
                    AS net_progressions,
                COALESCE(wm.deals_won, 0) + COALESCE(lm.deals_lost, 0) AS deals_closed,
                COALESCE(lm.deals_lost, 0) AS deals_lost
            FROM owners_week ow
            LEFT JOIN won_moves wm USING (week_start, deal_owner)
            LEFT JOIN lost_moves lm USING (week_start, deal_owner)
            LEFT JOIN created cr USING (week_start, deal_owner)
            LEFT JOIN progressions pr USING (week_start, deal_owner)
            WHERE ow.deal_owner IS NOT NULL
        ),
        team_med AS (
            SELECT week_start,
                MEDIAN(CASE WHEN deals_closed >= 3
                            THEN 100.0 * deals_won / NULLIF(deals_closed, 0) END)
                    AS median_win_rate
            FROM base GROUP BY week_start
        ),
        rated AS (
            SELECT
                b.*,
                (b.deals_closed < 3) AS low_volume,
                CASE WHEN b.deals_closed >= 3
                     THEN 100.0 * b.deals_won / NULLIF(b.deals_closed, 0)
                     ELSE COALESCE(tm.median_win_rate, 0) END AS win_rate
            FROM base b LEFT JOIN team_med tm USING (week_start)
        ),
        ranked AS (
            SELECT r.*,
                100.0 * PERCENT_RANK() OVER (
                    PARTITION BY week_start ORDER BY bookings_won_usd) AS pct_bookings,
                100.0 * PERCENT_RANK() OVER (
                    PARTITION BY week_start ORDER BY pipeline_created_usd) AS pct_pipeline_created,
                100.0 * PERCENT_RANK() OVER (
                    PARTITION BY week_start ORDER BY net_progressions) AS pct_net_progressions,
                100.0 * PERCENT_RANK() OVER (
                    PARTITION BY week_start ORDER BY win_rate) AS pct_win_rate
            FROM rated r
        ),
        scored AS (
            SELECT *,
                {w['bookings']} * pct_bookings
                    + {w['pipeline_created']} * pct_pipeline_created
                    + {w['net_progressions']} * pct_net_progressions
                    + {w['win_rate']} * pct_win_rate AS composite_score
            FROM ranked
        )
        SELECT
            week_start, deal_owner, bookings_won_usd, deals_won,
            pipeline_created_usd, deals_created, forward_moves, backward_moves,
            net_progressions, deals_closed, deals_lost,
            ROUND(win_rate, 1) AS win_rate, low_volume,
            ROUND(pct_bookings, 1), ROUND(pct_pipeline_created, 1),
            ROUND(pct_net_progressions, 1), ROUND(pct_win_rate, 1),
            ROUND(composite_score, 2) AS composite_score,
            RANK() OVER (PARTITION BY week_start ORDER BY composite_score DESC)
                AS rank_in_week,
            NOW() AS computed_at
        FROM scored
        ORDER BY week_start, composite_score DESC
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_weekly_rep_leaderboard", fetch=True)
    print(f"  rpt_weekly_rep_leaderboard: {rows[0][0] if rows else 0} rows")


def build_weekly_slippage():
    """Week-over-week close-date pushes from fact_deal_weekly_snapshot.

    A deal slips when this week's close_date is later than the prior week's snapshot.
    Needs >= 2 weekly snapshots; empty until history accrues (the report falls back
    to the existing overdue flag, labelled overdue, in the meantime).
    """
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_weekly_slippage")
    weeks = execute_sql(
        "SELECT COUNT(DISTINCT week_start) FROM fact_deal_weekly_snapshot", fetch=True
    )
    n = weeks[0][0] if weeks else 0
    if n < 2:
        print(f"  rpt_weekly_slippage: only {n} weekly snapshot(s) — need 2+ for WoW slip")
        return
    execute_sql("""
        INSERT INTO rpt_weekly_slippage (
            week_start, deal_id, dealname, pipeline, deal_owner,
            prev_close_date, close_date, days_slipped, out_of_quarter,
            amount_usd, weighted_amount, country, computed_at
        )
        WITH ordered AS (
            SELECT
                s.*,
                LAG(close_date) OVER (
                    PARTITION BY deal_id ORDER BY week_start) AS prev_close_date
            FROM fact_deal_weekly_snapshot s
        )
        SELECT
            o.week_start, o.deal_id,
            COALESCE(d.dealname, 'Unknown deal') AS dealname,
            o.pipeline, o.deal_owner,
            o.prev_close_date, o.close_date,
            (o.close_date - o.prev_close_date) AS days_slipped,
            DATE_TRUNC('quarter', o.close_date)
                > DATE_TRUNC('quarter', o.prev_close_date) AS out_of_quarter,
            o.amount_usd, o.weighted_amount, o.country,
            NOW() AS computed_at
        FROM ordered o
        LEFT JOIN deals d ON d.id = o.deal_id
        WHERE o.prev_close_date IS NOT NULL
          AND o.close_date IS NOT NULL
          AND o.close_date > o.prev_close_date
        ORDER BY o.week_start DESC, o.weighted_amount DESC NULLS LAST
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_weekly_slippage", fetch=True)
    print(f"  rpt_weekly_slippage: {rows[0][0] if rows else 0} rows ({n} weekly snapshots)")


def build_weekly_management():
    build_weekly_calendar()
    build_weekly_stage_changes()
    build_weekly_deal_movement_summary()
    build_activity_data_quality()
    build_weekly_deal_activity()
    build_weekly_management_summary()
    build_weekly_country_summary()
    build_deal_weekly_snapshot()
    build_weekly_rep_leaderboard()
    build_weekly_slippage()
    rows = execute_sql("SELECT COUNT(*) FROM rpt_weekly_management_summary", fetch=True)
    print(f"  rpt_weekly_management_summary: {rows[0][0] if rows else 0} rows")


def build_forecast_summary():
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_forecast_summary")
    execute_sql(f"""
        INSERT INTO rpt_forecast_summary
        SELECT
            pipeline, deal_owner,
            COUNT(*) FILTER (
                WHERE (cls_open OR cls_stalled)
            ) AS open_deals,
            ROUND(SUM(amount_usd) FILTER (
                WHERE (cls_open OR cls_stalled)
            )::NUMERIC, 2) AS raw_pipeline_value,
            -- amount × probability. NOT hs_forecast_amount: in this HubSpot export
            -- it equals the raw amount (unweighted), so preferring it disabled the
            -- weighting (~4.5x overstatement). 0.5 default is dead code (prob 100%
            -- populated, 0–100 scale). Money is currency-quarantined (see DEALS_CLS).
            ROUND(SUM(CASE
                WHEN (cls_open OR cls_stalled)
                THEN amount_usd * COALESCE(TRY_CAST(probability AS DOUBLE) / 100.0, 0.5)
                ELSE 0
            END)::NUMERIC, 2) AS probability_weighted_value,
            ROUND(SUM(amount_usd) FILTER (
                WHERE cls_won
                  AND EXTRACT(YEAR FROM closedate::TIMESTAMP) = EXTRACT(YEAR FROM CURRENT_DATE)
            )::NUMERIC, 2) AS won_ytd,
            CURRENT_DATE AS snapshot_date,
            NOW() AS created_at
        FROM ({DEALS_CLS}) deals
        WHERE pipeline IS NOT NULL
        GROUP BY pipeline, deal_owner
        ORDER BY raw_pipeline_value DESC NULLS LAST
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_forecast_summary", fetch=True)
    print(f"  rpt_forecast_summary: {rows[0][0] if rows else 0} rows")


def build_pipeline_delta():
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_pipeline_delta")

    snap_days = execute_sql(
        "SELECT COUNT(DISTINCT snapshot_date) FROM rpt_deals_snapshot", fetch=True
    )
    n = snap_days[0][0] if snap_days else 0

    if n < 2:
        print(f"  rpt_pipeline_delta: only {n} snapshot day(s) — need 7+ for WoW delta")
        return

    execute_sql("""
        INSERT INTO rpt_pipeline_delta
        WITH today_snap AS (
            SELECT pipeline, stage_name, deal_count, total_amount
            FROM rpt_deals_snapshot
            WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM rpt_deals_snapshot)
        ),
        week_ago AS (
            SELECT pipeline, stage_name, deal_count, total_amount
            FROM rpt_deals_snapshot
            WHERE snapshot_date = (
                SELECT MAX(snapshot_date) FROM rpt_deals_snapshot
                WHERE snapshot_date <= CURRENT_DATE - INTERVAL '7 days'
            )
        )
        SELECT
            t.pipeline, t.stage_name,
            t.deal_count AS deals_today,
            COALESCE(w.deal_count, 0) AS deals_7d_ago,
            t.deal_count - COALESCE(w.deal_count, 0) AS deal_count_delta_7d,
            COALESCE(t.total_amount, 0) AS amount_today,
            COALESCE(w.total_amount, 0) AS amount_7d_ago,
            COALESCE(t.total_amount, 0) - COALESCE(w.total_amount, 0) AS amount_delta_7d,
            ROUND(
                (COALESCE(t.total_amount, 0) - COALESCE(w.total_amount, 0)) * 100.0 /
                NULLIF(COALESCE(w.total_amount, 0), 0),
            2) AS amount_delta_pct,
            NOW() AS computed_at
        FROM today_snap t
        LEFT JOIN week_ago w USING (pipeline, stage_name)
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_pipeline_delta", fetch=True)
    print(f"  rpt_pipeline_delta: {rows[0][0] if rows else 0} rows ({n} snapshot days)")


def build_company_deal_profile():
    _ensure_tables()
    execute_sql("TRUNCATE TABLE rpt_company_deal_profile")
    execute_sql(f"""
        INSERT INTO rpt_company_deal_profile (
            deal_id, dealname, pipeline, dealstage_name, amount, deal_owner,
            is_won, is_lost, company_name, industry, country, country_raw,
            geography_basis, geography_status, city, numberofemployees,
            annualrevenue, company_size_segment, revenue_tier, created_at
        )
        SELECT
            d.id AS deal_id, d.dealname, d.pipeline, d.dealstage_name, d.amount, d.deal_owner,
            d.cls_won  AS is_won,
            d.cls_lost AS is_lost,
            c.name AS company_name, c.industry,
            COALESCE(g.country, 'Unknown') AS country,
            g.country_raw,
            COALESCE(g.geography_basis, 'Unavailable') AS geography_basis,
            COALESCE(g.geography_status, 'No geography record') AS geography_status,
            c.city,
            c.numberofemployees, c.annualrevenue,
            CASE
                WHEN c.numberofemployees IS NULL THEN 'Unknown'
                WHEN c.numberofemployees < 50    THEN 'SMB'
                WHEN c.numberofemployees < 500   THEN 'Mid-Market'
                WHEN c.numberofemployees < 5000  THEN 'Enterprise'
                ELSE 'Large Enterprise'
            END AS company_size_segment,
            CASE
                WHEN c.annualrevenue IS NULL        THEN 'Unknown'
                WHEN c.annualrevenue < 1000000      THEN '<$1M'
                WHEN c.annualrevenue < 10000000     THEN '$1M-$10M'
                WHEN c.annualrevenue < 100000000    THEN '$10M-$100M'
                ELSE '$100M+'
            END AS revenue_tier,
            NOW() AS created_at
        FROM ({DEALS_CLS}) d
        LEFT JOIN dim_deal_geography g ON g.deal_id = d.id
        LEFT JOIN companies c ON c.id = g.company_id
        WHERE d.pipeline IS NOT NULL
    """)
    total = execute_sql("SELECT COUNT(*) FROM rpt_company_deal_profile", fetch=True)
    matched = execute_sql(
        "SELECT COUNT(*) FROM rpt_company_deal_profile WHERE company_name IS NOT NULL",
        fetch=True,
    )
    t = total[0][0] if total else 0
    m = matched[0][0] if matched else 0
    print(f"  rpt_company_deal_profile: {t} rows ({m} linked, {t - m} unmatched)")


def build_source_attribution():
    _ensure_tables()
    execute_sql("ALTER TABLE rpt_source_attribution ADD COLUMN IF NOT EXISTS channel VARCHAR")
    execute_sql("ALTER TABLE rpt_source_attribution ADD COLUMN IF NOT EXISTS stalled_deals INTEGER")
    execute_sql("TRUNCATE TABLE rpt_source_attribution")
    execute_sql(f"""
        INSERT INTO rpt_source_attribution
            (pipeline, source_channel, channel, first_touch_campaign, total_deals,
             won_deals, open_deals, stalled_deals, total_pipeline_value, won_value,
             win_rate_pct, avg_won_deal_size, created_at)
        SELECT
            pipeline,
            COALESCE(hs_analytics_source, 'Unknown') AS source_channel,
            COALESCE(channel, 'Unknown') AS channel,
            COALESCE(hs_first_touch_converting_campaign, 'Direct / No Campaign')
                AS first_touch_campaign,
            COUNT(*) AS total_deals,
            COUNT(*) FILTER (WHERE cls_won) AS won_deals,
            COUNT(*) FILTER (WHERE cls_open) AS open_deals,
            COUNT(*) FILTER (WHERE cls_stalled) AS stalled_deals,
            ROUND(SUM(amount_usd)::NUMERIC, 2) AS total_pipeline_value,
            ROUND(SUM(amount_usd) FILTER (WHERE cls_won)::NUMERIC, 2) AS won_value,
            ROUND(
                COUNT(*) FILTER (WHERE cls_won) * 100.0 /
                NULLIF(COUNT(*) FILTER (WHERE cls_won OR cls_lost), 0),
            2) AS win_rate_pct,
            ROUND(AVG(amount_usd) FILTER (WHERE cls_won)::NUMERIC, 2)
                AS avg_won_deal_size,
            NOW() AS created_at
        FROM ({DEALS_CLS}) deals
        WHERE pipeline IS NOT NULL
        GROUP BY pipeline, hs_analytics_source, channel, hs_first_touch_converting_campaign
        ORDER BY won_value DESC NULLS LAST
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_source_attribution", fetch=True)
    print(f"  rpt_source_attribution: {rows[0][0] if rows else 0} rows")


def build_forecast_detail():
    """Append today's deal-level forecast rows. Companion to rpt_forecast_summary."""
    today = _today()
    execute_sql(f"DELETE FROM rpt_forecast_detail WHERE snapshot_date = '{today}'")
    execute_sql(f"""
        INSERT INTO rpt_forecast_detail (
            snapshot_date, deal_id, dealname, pipeline, deal_owner, amount,
            probability, weighted_amount, hs_forecast_amount, closedate,
            is_close_date_slipped, current_stage_name, days_in_current_stage,
            is_stalled
        )
        SELECT
            '{today}'::DATE,
            id,
            dealname,
            pipeline,
            deal_owner,
            -- money columns are currency-quarantined (USD/blank only; non-USD ->
            -- NULL) so a non-USD face value can't masquerade as a USD figure or
            -- sort to the top of the weighted list. The deal still appears (by
            -- name/owner) with blank value. See logic/foundations.md §8.
            amount_usd,
            TRY_CAST(probability AS DOUBLE),
            -- weighted = amount × probability. NOT hs_forecast_amount, which equals
            -- the raw amount in this export and would disable the weighting.
            amount_usd * COALESCE(TRY_CAST(probability AS DOUBLE) / 100.0, 0.5)
                AS weighted_amount,
            hs_forecast_amount_usd,
            closedate::DATE,
            COALESCE(closedate IS NOT NULL AND closedate::DATE < CURRENT_DATE, FALSE),
            dealstage_name,
            -- true days in current stage from deal_stage_history; proxy fallback.
            (CURRENT_DATE - COALESCE(
                (SELECT MAX(h.entered_at)::DATE FROM deal_stage_history h
                  WHERE h.deal_id = deals.id AND h.exited_at IS NULL),
                hs_lastmodifieddate::DATE))::INTEGER,
            COALESCE(cls_stalled, FALSE) AS is_stalled
        FROM ({DEALS_CLS}) deals
        WHERE pipeline IS NOT NULL
          AND (cls_open OR cls_stalled)
        ORDER BY amount_usd * COALESCE(TRY_CAST(probability AS DOUBLE) / 100.0, 0.5)
            DESC NULLS LAST
    """)
    rows = execute_sql(
        f"SELECT COUNT(*) FROM rpt_forecast_detail WHERE snapshot_date = '{today}'",
        fetch=True,
    )
    print(f"  rpt_forecast_detail: {rows[0][0] if rows else 0} rows for {today}")


def build_deal_stage_time_detail():
    """
    Replace rpt_deal_stage_time_detail with every completed stage residency from
    deal_stage_history, benchmarked against mv_stage_velocity_benchmarks.
    """
    execute_sql("TRUNCATE TABLE rpt_deal_stage_time_detail")
    execute_sql("""
        INSERT INTO rpt_deal_stage_time_detail (
            deal_id, dealname, pipeline, deal_owner, stage_name, stage_order,
            direction, entered_at, exited_at, days_in_stage,
            median_days_benchmark, p90_days_benchmark, vs_median_ratio, is_outlier
        )
        SELECT
            dsh.deal_id,
            dsh.dealname,
            dsh.pipeline,
            d.deal_owner,
            dsh.to_stage_name,
            dsh.stage_order_to,
            dsh.direction,
            dsh.entered_at,
            dsh.exited_at,
            dsh.days_in_stage,
            bm.median_days,
            bm.p90_days,
            CASE WHEN bm.median_days > 0
                 THEN ROUND((dsh.days_in_stage / bm.median_days)::NUMERIC, 3)
                 END AS vs_median_ratio,
            COALESCE(bm.p90_days IS NOT NULL AND dsh.days_in_stage > bm.p90_days, FALSE)
        FROM deal_stage_history dsh
        JOIN deals d ON d.id = dsh.deal_id
        LEFT JOIN mv_stage_velocity_benchmarks bm
            ON bm.pipeline = dsh.pipeline AND bm.to_stage_name = dsh.to_stage_name
        WHERE dsh.exited_at IS NOT NULL
          AND dsh.days_in_stage IS NOT NULL
          AND dsh.direction NOT IN ('STALLED', 'BACKWARD')
        ORDER BY dsh.pipeline, dsh.stage_order_to, dsh.days_in_stage DESC
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_deal_stage_time_detail", fetch=True)
    print(f"  rpt_deal_stage_time_detail: {rows[0][0] if rows else 0} rows")


def run_etl():
    print("\n=== Progression ETL ===")
    build_deal_stage_aging()
    build_deal_last_activity()
    build_deal_weekly_review()
    build_weekly_management()
    build_forecast_summary()
    build_pipeline_delta()
    build_company_deal_profile()
    build_source_attribution()
    build_forecast_detail()
    build_deal_stage_time_detail()
    print("Progression ETL complete")


if __name__ == "__main__":
    run_etl()
