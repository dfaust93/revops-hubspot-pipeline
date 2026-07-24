"""Read-only DuckDB data layer for the Streamlit dashboard.

Read-only on purpose: the app must never lock or mutate the database while the
pipeline (run_pipeline.py) is writing to it. The connection is cached once per
process via st.cache_resource; every query runs on a fresh .cursor() so
concurrent Streamlit sessions/threads don't share one execution context.
"""

import os

import duckdb
import pandas as pd
import streamlit as st

# Same file the pipeline writes — mirror of dashboard/deals.py:21-23.
DB_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hubspot_deals.duckdb"
)


@st.cache_resource
def _con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(DB_FILE, read_only=True)


@st.cache_data(ttl=300, show_spinner=False)
def q(sql: str, params: tuple | None = None) -> pd.DataFrame:
    """Run a read-only query, return a DataFrame. Results cached for 5 min."""
    return _con().cursor().execute(sql, list(params or [])).fetchdf()


@st.cache_data(ttl=300, show_spinner=False)
def table(name: str, history: bool = False) -> pd.DataFrame:
    """Load a whole report table (they are small — max ~10k rows).

    Tables carrying a snapshot_date column are daily snapshots (one row per
    entity per day). By default only the latest snapshot is returned, so callers
    can't accidentally sum/count across retained days (the page-1 "Deals tracked"
    = deals × #days bug). Pass history=True for trend/lookback views that need
    every snapshot. The snapshot_date column is detected the same way freshness()
    finds its as-of column, via information_schema."""
    if not history:
        cols = q(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            (name,),
        )["column_name"].tolist()
        if "snapshot_date" in cols:
            return q(
                f'SELECT * FROM "{name}" '
                f'WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM "{name}")'
            )
    return q(f'SELECT * FROM "{name}"')


@st.cache_data(ttl=300, show_spinner=False)
def owner_name_map() -> dict:
    """owner_id → human name from dim_owners (raw deal_owner ids on rpt_* tables
    are not human-readable). Null/unmatched ids fall back to 'Unassigned'."""
    df = q("SELECT owner_id, name FROM dim_owners")
    m = dict(zip(df["owner_id"], df["name"])) if not df.empty else {}
    m.setdefault("__unassigned__", "Unassigned")
    return m


def owner_names(series, mapping: dict | None = None):
    """Map owner ids to names. Null/unknown/unmatched ids → 'Unassigned' so they
    stay consistent with rpt_owner_performance and filterable via the Unassigned
    bucket (never leak a raw id into the UI)."""
    m = mapping or owner_name_map()

    def _name(v):
        if v is None or (isinstance(v, float) and v != v):  # None / NaN
            return "Unassigned"
        return m.get(v, "Unassigned")

    return series.map(_name)


_FRESHNESS_COLS = ("computed_at", "created_at", "snapshot_date", "run_at")


@st.cache_data(ttl=300, show_spinner=False)
def freshness(table_name: str, col: str | None = None) -> str:
    """Max as-of timestamp of a report table. Auto-detects the timestamp column
    (tables differ: computed_at / created_at / snapshot_date) unless col given."""
    if col is None:
        cols = q(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            (table_name,),
        )["column_name"].tolist()
        col = next((c for c in _FRESHNESS_COLS if c in cols), None)
        if col is None:
            return ""
    df = q(f'SELECT MAX("{col}") AS ts FROM "{table_name}"')
    return "" if df.empty or pd.isna(df.loc[0, "ts"]) else str(df.loc[0, "ts"])


@st.cache_data(ttl=300, show_spinner=False)
def distinct(table_name: str, col: str) -> list:
    df = q(f'SELECT DISTINCT "{col}" AS v FROM "{table_name}" WHERE "{col}" IS NOT NULL ORDER BY 1')
    return df["v"].tolist()


@st.cache_data(ttl=300, show_spinner=False)
def deals_base() -> pd.DataFrame:
    """Per-deal frame backing every create-date-filtered view.

    Joins dim_stage for canonical funnel order + open/won/lost class. The join is
    on stage_id alone — it is the globally-unique PK, and deals.pipeline is a
    stale/renamed label, so joining on (stage_id, pipeline) dropped ~65 deals onto
    the old ILIKE fallback. Typed columns (amount, prob, dates) are parsed once here.
    """
    return q(
        """
        SELECT
            d.id, d.dealname, d.pipeline, d.deal_owner,
            COALESCE(s.stage_name, d.dealstage_name)              AS stage_label,
            s.canonical_order                                     AS stage_order,
            TRY_CAST(d.createdate AS DATE)                        AS create_date,
            TRY_CAST(d.closedate  AS DATE)                        AS close_date,
            TRY_CAST(d.amount AS DOUBLE)                          AS amount,
            TRY_CAST(d.probability AS DOUBLE)                     AS prob,
            d.channel                                             AS channel,
            d.hs_analytics_source                                 AS source_channel,
            COALESCE(s.is_won,  FALSE)                            AS is_won,
            COALESCE(s.is_lost, FALSE)                            AS is_lost,
            COALESCE(s.is_open, FALSE)                            AS is_open,
            COALESCE(s.is_stalled, FALSE)                         AS is_stalled
        FROM deals d
        LEFT JOIN dim_stage s ON d.dealstage = s.stage_id
        """
    )
