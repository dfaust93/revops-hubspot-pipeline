"""
analytics/lifecycle.py — Lifecycle metrics based on stage history and outcomes.
"""

from datetime import date
from core.db import execute_sql
from analytics.pipeline import DEALS_CLS


def _today() -> str:
    return date.today().isoformat()


def build_stage_dwell_time():
    execute_sql("""
        CREATE OR REPLACE TABLE rpt_stage_dwell_time AS
        SELECT
            dsh.pipeline,
            dsh.to_stage_name AS stage_name,
            dsh.stage_order_to AS stage_order,
            COUNT(*) AS sample_size,
            ROUND(AVG(dsh.days_in_stage)::NUMERIC, 2) AS avg_days_in_stage,
            ROUND(quantile_cont(dsh.days_in_stage, 0.5)::NUMERIC, 2) AS median_days_in_stage,
            ROUND(quantile_cont(dsh.days_in_stage, 0.9)::NUMERIC, 2) AS p90_days_in_stage,
            ROUND(MIN(dsh.days_in_stage)::NUMERIC, 2) AS min_days_in_stage,
            ROUND(MAX(dsh.days_in_stage)::NUMERIC, 2) AS max_days_in_stage,
            NOW() AS computed_at
        FROM deal_stage_history dsh
        WHERE dsh.days_in_stage IS NOT NULL
          AND dsh.stage_order_to IS NOT NULL
          AND dsh.direction != 'STALLED'
        GROUP BY dsh.pipeline, dsh.to_stage_name, dsh.stage_order_to
        ORDER BY dsh.pipeline, dsh.stage_order_to
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_stage_dwell_time", fetch=True)
    print(f"  rpt_stage_dwell_time: {rows[0][0] if rows else 0} rows")


def build_stage_conversion_rates():
    execute_sql("""
        CREATE OR REPLACE TABLE rpt_stage_conversion_rates AS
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
            ROUND(t.transition_count * 100.0 / NULLIF(st.total_exits, 0), 2) AS transition_pct,
            NOW() AS computed_at
        FROM transitions t
        JOIN stage_totals st
          ON st.pipeline = t.pipeline
         AND st.from_stage_name = t.from_stage_name
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_stage_conversion_rates", fetch=True)
    print(f"  rpt_stage_conversion_rates: {rows[0][0] if rows else 0} rows")


def build_deal_stage_milestones():
    execute_sql("""
        CREATE OR REPLACE TABLE rpt_deal_stage_milestones AS
        WITH stage_milestones AS (
            SELECT
                dsh.deal_id,
                MIN(CASE WHEN dsh.to_stage_name = 'NDA'
                    THEN dsh.entered_at END)                                        AS date_entered_nda,
                MIN(CASE WHEN dsh.to_stage_name IN (
                        'POC', 'POC (mindox)', 'Trial/POC',
                        'Free Trial Stage', 'Free Trial', 'Receive Samples (mindox)'
                    ) THEN dsh.entered_at END)                                      AS date_entered_poc,
                MIN(CASE WHEN dsh.to_stage_name IN (
                        'Proposal Stage', 'Proposal Submitted',
                        'Preliminary Quote Submitted', 'Commercials', 'Term Sheet'
                    ) THEN dsh.entered_at END)                                      AS date_entered_proposal,
                MIN(CASE WHEN dsh.direction = 'TERMINAL'
                    THEN dsh.entered_at END)                                        AS date_closed,
                MAX(CASE
                    WHEN dsh.direction = 'TERMINAL' AND tstg.is_won  THEN 'Won'
                    WHEN dsh.direction = 'TERMINAL' AND tstg.is_lost THEN 'Lost'
                END)                                                                AS close_status,
                ROUND(SUM(CASE WHEN dsh.to_stage_name IN (
                        'POC', 'POC (mindox)', 'Trial/POC',
                        'Free Trial Stage', 'Free Trial', 'Receive Samples (mindox)'
                    ) THEN dsh.days_in_stage END)::NUMERIC, 2)                     AS days_in_poc
            FROM deal_stage_history dsh
            LEFT JOIN dim_stage tstg ON dsh.to_stage_id = tstg.stage_id
            GROUP BY dsh.deal_id
        ),
        sql_milestones AS (
            -- SQL = first activity with 'demo' in subject linked to the deal
            SELECT
                deal_id,
                MIN(hs_timestamp) AS date_entered_sql
            FROM activities
            WHERE subject ILIKE '%demo%'
              AND deal_id IS NOT NULL
            GROUP BY deal_id
        )
        SELECT
            d.id                                                                    AS deal_id,
            d.dealname,
            d.pipeline,
            d.deal_owner,
            d.createdate,
            sq.date_entered_sql,
            sm.date_entered_nda,
            sm.date_entered_poc,
            sm.date_entered_proposal,
            sm.date_closed,
            sm.close_status,
            -- Days in SQL: first demo → whichever of NDA / PoC comes first
            CASE WHEN EXTRACT(EPOCH FROM (
                    CASE
                        WHEN sm.date_entered_nda IS NOT NULL
                         AND sm.date_entered_poc IS NOT NULL
                            THEN LEAST(sm.date_entered_nda, sm.date_entered_poc)
                        WHEN sm.date_entered_nda IS NOT NULL THEN sm.date_entered_nda
                        WHEN sm.date_entered_poc IS NOT NULL THEN sm.date_entered_poc
                        ELSE NULL
                    END - sq.date_entered_sql
                )) < 0 THEN NULL ELSE ROUND(
                EXTRACT(EPOCH FROM (
                    CASE
                        WHEN sm.date_entered_nda IS NOT NULL
                         AND sm.date_entered_poc IS NOT NULL
                            THEN LEAST(sm.date_entered_nda, sm.date_entered_poc)
                        WHEN sm.date_entered_nda IS NOT NULL THEN sm.date_entered_nda
                        WHEN sm.date_entered_poc IS NOT NULL THEN sm.date_entered_poc
                        ELSE NULL
                    END - sq.date_entered_sql
                )) / 86400.0,
            2) END                                                                  AS days_in_sql,
            sm.days_in_poc,
            -- Total cycle time: SQL (first demo) → close date
            CASE WHEN sm.date_closed < sq.date_entered_sql THEN NULL ELSE ROUND(
                EXTRACT(EPOCH FROM (sm.date_closed - sq.date_entered_sql)) / 86400.0,
            2) END                                                                  AS total_cycle_time_days,
            NOW()                                                                   AS computed_at
        FROM deals d
        LEFT JOIN stage_milestones sm ON d.id = sm.deal_id
        LEFT JOIN sql_milestones   sq ON d.id = sq.deal_id
    """)
    rows = execute_sql("SELECT COUNT(*) FROM rpt_deal_stage_milestones", fetch=True)
    print(f"  rpt_deal_stage_milestones: {rows[0][0] if rows else 0} rows")


def run_etl():
    today = _today()
    print("\n=== Lifecycle ETL ===")
    build_stage_dwell_time()
    build_stage_conversion_rates()
    build_deal_stage_milestones()
    print("Lifecycle ETL complete")


if __name__ == "__main__":
    run_etl()
