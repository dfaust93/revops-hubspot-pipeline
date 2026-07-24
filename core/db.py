"""
Shared database layer — DuckDB only.
All ETL/analytics modules use execute_sql()/bulk_upsert() against DuckDB.
"""

import os
import logging
from datetime import datetime
from contextlib import contextmanager

import duckdb

logger = logging.getLogger(__name__)

DUCKDB_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "hubspot_deals.duckdb",
)


def _duckdb_open():
    con = duckdb.connect(DUCKDB_FILE)
    _duckdb_maybe_migrate(con)
    return con


def _duckdb_maybe_migrate(con):
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS etl_watermarks (
            etl_name    VARCHAR PRIMARY KEY,
            last_run_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS deals (
            id                                 VARCHAR PRIMARY KEY,
            dealname                           VARCHAR,
            amount                             DOUBLE,
            dealstage                          VARCHAR,
            dealstage_name                     VARCHAR,
            pipeline                           VARCHAR,
            company_id                         VARCHAR,
            closedate                          TIMESTAMP,
            createdate                         TIMESTAMP,
            hs_lastmodifieddate                TIMESTAMP,
            hs_object_id                       VARCHAR,
            deal_owner                         VARCHAR,
            deal_currency                      VARCHAR,
            hs_forecast_amount                 DOUBLE,
            probability                        DOUBLE,
            hs_analytics_source                VARCHAR,
            hs_first_touch_converting_campaign VARCHAR,
            hs_last_touch_converting_campaign  VARCHAR,
            channel                            VARCHAR,
            is_won                             BOOLEAN,
            is_closed                          BOOLEAN,
            is_loss                            BOOLEAN,
            applicable_loan_products           VARCHAR,
            updated_at                         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # Backfill column onto pre-existing deals tables (CREATE IF NOT EXISTS won't alter).
    con.execute(
        "ALTER TABLE deals ADD COLUMN IF NOT EXISTS applicable_loan_products VARCHAR"
    )
    con.execute("ALTER TABLE deals ADD COLUMN IF NOT EXISTS company_id VARCHAR")
    con.execute("ALTER TABLE deals ADD COLUMN IF NOT EXISTS channel VARCHAR")
    # Raw pre-FX-normalization values, preserved by the normalize stage before it
    # converts a non-USD amount to USD (there is no bronze layer). NULL until a
    # deal is converted; populated once, then never overwritten.
    con.execute("ALTER TABLE deals ADD COLUMN IF NOT EXISTS amount_original DOUBLE")
    con.execute("ALTER TABLE deals ADD COLUMN IF NOT EXISTS currency_original VARCHAR")

    # Owner dimension — populated from the HubSpot owners API (etl/owners.py).
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS dim_owners (
            owner_id    VARCHAR PRIMARY KEY,
            name        VARCHAR NOT NULL,
            email       VARCHAR,
            is_active   BOOLEAN,
            computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS companies (
            id               VARCHAR PRIMARY KEY,
            name             VARCHAR,
            domain           VARCHAR,
            industry         VARCHAR,
            annualrevenue    DOUBLE,
            numberofemployees INTEGER,
            city             VARCHAR,
            state            VARCHAR,
            country          VARCHAR,
            phone            VARCHAR,
            hs_lead_status   VARCHAR,
            hubspot_owner_id VARCHAR,
            createdate       TIMESTAMP,
            lastmodifieddate TIMESTAMP,
            updated_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS contacts (
            id               VARCHAR PRIMARY KEY,
            email            VARCHAR,
            firstname        VARCHAR,
            lastname         VARCHAR,
            full_name        VARCHAR,
            phone            VARCHAR,
            company          VARCHAR,
            company_id       VARCHAR,
            jobtitle         VARCHAR,
            hs_lead_status   VARCHAR,
            hs_lead_score    VARCHAR,
            lifecyclestage   VARCHAR,
            hubspot_owner_id VARCHAR,
            createdate       TIMESTAMP,
            lastmodifieddate TIMESTAMP,
            updated_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS activities (
            id               VARCHAR PRIMARY KEY,
            activity_type    VARCHAR,
            activity_created_at TIMESTAMP,
            activity_updated_at TIMESTAMP,
            archived         BOOLEAN,
            hs_timestamp     TIMESTAMP,
            subject          VARCHAR,
            body             VARCHAR,
            direction        VARCHAR,
            status           VARCHAR,
            outcome          VARCHAR,
            location         VARCHAR,
            meeting_start    TIMESTAMP,
            meeting_end      TIMESTAMP,
            call_to_number   VARCHAR,
            task_priority    VARCHAR,
            task_type        VARCHAR,
            task_due_date    TIMESTAMP,
            hubspot_owner_id VARCHAR,
            deal_id          VARCHAR,
            contact_id       VARCHAR,
            company_id       VARCHAR,
            ingested_at      TIMESTAMP
        )
        """
    )
    con.execute(
        "ALTER TABLE activities ADD COLUMN IF NOT EXISTS activity_created_at TIMESTAMP"
    )
    con.execute(
        "ALTER TABLE activities ADD COLUMN IF NOT EXISTS activity_updated_at TIMESTAMP"
    )
    con.execute("ALTER TABLE activities ADD COLUMN IF NOT EXISTS archived BOOLEAN")
    con.execute("ALTER TABLE activities ADD COLUMN IF NOT EXISTS ingested_at TIMESTAMP")

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS activity_associations (
            activity_type       VARCHAR NOT NULL,
            activity_id         VARCHAR NOT NULL,
            object_type         VARCHAR NOT NULL,
            object_id           VARCHAR NOT NULL,
            association_category VARCHAR,
            association_type_id BIGINT,
            association_label   VARCHAR,
            is_primary          BOOLEAN DEFAULT FALSE,
            ingested_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (activity_type, activity_id, object_type, object_id,
                    association_type_id)
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS activity_deal_attribution (
            activity_type         VARCHAR NOT NULL,
            activity_id           VARCHAR NOT NULL,
            deal_id               VARCHAR,
            attribution_method    VARCHAR NOT NULL,
            attribution_confidence VARCHAR NOT NULL,
            candidate_deal_count  INTEGER NOT NULL,
            computed_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (activity_type, activity_id)
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_activity_associations (
            activity_id   VARCHAR NOT NULL,
            activity_type VARCHAR NOT NULL,
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (activity_id, activity_type)
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS deal_stage_history (
            id               BIGINT,
            deal_id          VARCHAR NOT NULL,
            dealname         VARCHAR,
            pipeline         VARCHAR NOT NULL,
            from_stage_id    VARCHAR,
            from_stage_name  VARCHAR,
            to_stage_id      VARCHAR NOT NULL,
            to_stage_name    VARCHAR NOT NULL,
            stage_order_from SMALLINT,
            stage_order_to   SMALLINT NOT NULL,
            entered_at       TIMESTAMP NOT NULL,
            exited_at        TIMESTAMP,
            days_in_stage    DOUBLE,
            direction        VARCHAR NOT NULL,
            source_type      VARCHAR,
            amount_at_change DOUBLE,
            amount_at_change_usd DOUBLE,
            created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (deal_id, entered_at)
        )
        """
    )
    con.execute(
        "ALTER TABLE deal_stage_history ADD COLUMN IF NOT EXISTS amount_at_change DOUBLE"
    )
    con.execute(
        "ALTER TABLE deal_stage_history ADD COLUMN IF NOT EXISTS amount_at_change_usd DOUBLE"
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS rpt_deal_velocity (
            id                        BIGINT,
            snapshot_date             DATE NOT NULL,
            deal_id                   VARCHAR NOT NULL,
            dealname                  VARCHAR,
            pipeline                  VARCHAR NOT NULL,
            deal_owner                VARCHAR,
            amount                    DOUBLE,
            current_stage_name        VARCHAR NOT NULL,
            current_stage_order       SMALLINT NOT NULL,
            stage_entered_at          TIMESTAMP,
            actual_days_in_stage      DOUBLE,
            expected_days_in_stage    DOUBLE,
            velocity_ratio            DOUBLE,
            benchmark_source          VARCHAR,
            last_transition_direction VARCHAR,
            backward_transitions_count INTEGER,
            days_since_last_activity  INTEGER,
            engagement_health         VARCHAR,
            velocity_category         VARCHAR NOT NULL,
            priority_score            DOUBLE NOT NULL,
            intervention_reason       VARCHAR,
            expected_close_date       DATE,
            is_close_date_slipped     BOOLEAN,
            computed_at               TIMESTAMP,
            is_whale                  BOOLEAN,
            is_zombie                 BOOLEAN,
            p90_days                  DOUBLE,
            path_penalty_applied      BOOLEAN
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS rpt_forecast_detail (
            snapshot_date         DATE NOT NULL,
            deal_id               VARCHAR NOT NULL,
            dealname              VARCHAR,
            pipeline              VARCHAR NOT NULL,
            deal_owner            VARCHAR,
            amount                DOUBLE,
            probability           DOUBLE,
            weighted_amount       DOUBLE,
            hs_forecast_amount    DOUBLE,
            closedate             DATE,
            is_close_date_slipped BOOLEAN,
            current_stage_name    VARCHAR,
            days_in_current_stage INTEGER,
            is_stalled            BOOLEAN,
            computed_at           TIMESTAMP
        )
        """
    )
    con.execute("ALTER TABLE rpt_forecast_detail ADD COLUMN IF NOT EXISTS is_stalled BOOLEAN")

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS rpt_deal_stage_time_detail (
            deal_id               VARCHAR NOT NULL,
            dealname              VARCHAR,
            pipeline              VARCHAR NOT NULL,
            deal_owner            VARCHAR,
            stage_name            VARCHAR NOT NULL,
            stage_order           SMALLINT,
            direction             VARCHAR,
            entered_at            TIMESTAMP NOT NULL,
            exited_at             TIMESTAMP,
            days_in_stage         DOUBLE,
            median_days_benchmark DOUBLE,
            p90_days_benchmark    DOUBLE,
            vs_median_ratio       DOUBLE,
            is_outlier            BOOLEAN,
            computed_at           TIMESTAMP
        )
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS rpt_deal_stage_milestones (
            deal_id                 VARCHAR NOT NULL,
            dealname                VARCHAR,
            pipeline                VARCHAR,
            deal_owner              VARCHAR,
            createdate              TIMESTAMP,
            date_entered_sql        TIMESTAMP,
            date_entered_nda        TIMESTAMP,
            date_entered_poc        TIMESTAMP,
            date_entered_proposal   TIMESTAMP,
            date_closed             TIMESTAMP,
            close_status            VARCHAR,
            days_in_sql             DOUBLE,
            days_in_poc             DOUBLE,
            total_cycle_time_days   DOUBLE,
            computed_at             TIMESTAMP
        )
        """
    )


@contextmanager
def get_conn():
    con = _duckdb_open()
    try:
        yield con
        con.commit()
    except Exception:
        try:
            con.rollback()
        except Exception:
            pass
        raise
    finally:
        con.close()


def execute_sql(sql: str, params=None, *, fetch=False):
    with get_conn() as con:
        if params is None:
            cur = con.execute(sql)
        else:
            cur = con.execute(sql, params)
        if fetch:
            return cur.fetchall()
    return None


def bulk_upsert(table, rows, conflict_col):
    if not rows:
        return 0

    conflict_cols = (
        [conflict_col] if isinstance(conflict_col, str) else list(conflict_col)
    )
    cols = list(rows[0].keys())
    update_cols = [c for c in cols if c not in conflict_cols]

    col_list = ", ".join(f'"{c}"' for c in cols)
    conflict_list = ", ".join(f'"{c}"' for c in conflict_cols)
    placeholders = ", ".join("?" for _ in cols)

    if update_cols:
        update_set = ", ".join(f'"{c}" = EXCLUDED."{c}"' for c in update_cols)
        sql = (
            f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"
            f" ON CONFLICT ({conflict_list}) DO UPDATE SET {update_set}"
        )
    else:
        sql = (
            f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"
            f" ON CONFLICT ({conflict_list}) DO NOTHING"
        )

    values = [tuple(r[c] for c in cols) for r in rows]
    with get_conn() as con:
        con.executemany(sql, values)

    return len(rows)


def truncate_and_insert(table: str, rows: list[dict]) -> int:
    if not rows:
        return 0

    cols = list(rows[0].keys())
    col_list = ", ".join(f'"{c}"' for c in cols)
    placeholders = ", ".join("?" for _ in cols)

    values = [tuple(r[c] for c in cols) for r in rows]
    with get_conn() as con:
        con.execute(f"DELETE FROM {table}")
        con.executemany(
            f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})", values
        )

    return len(rows)


def get_watermark(etl_name: str):
    rows = execute_sql(
        "SELECT last_run_at FROM etl_watermarks WHERE etl_name = ?",
        (etl_name,),
        fetch=True,
    )
    return rows[0][0] if rows else None


def set_watermark(etl_name: str) -> None:
    now = datetime.utcnow()
    execute_sql(
        """
        INSERT INTO etl_watermarks (etl_name, last_run_at)
        VALUES (?, ?)
        ON CONFLICT (etl_name) DO UPDATE SET last_run_at = ?
        """,
        (etl_name, now, now),
    )
