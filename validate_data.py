#!/usr/bin/env python3
"""
Validation checks for DuckDB outputs.

Usage:
  python validate_data.py        # fast checks
  python validate_data.py --full # deep checks
"""

import argparse
import os
import sys
from datetime import date

try:
    import duckdb
except Exception as exc:
    print(f"DuckDB not available: {exc}")
    sys.exit(1)


DB_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "hubspot_deals.duckdb"
)
NULL_RATE_THRESHOLD = 0.05

REQUIRED_TABLES = [
    "deals",
    "rpt_deal_velocity",
    "rpt_owner_performance",
    "rpt_deals_snapshot",
]

KEY_COLUMNS = [
    "dealstage",
    "pipeline",
    "createdate",
    "hs_lastmodifieddate",
]


def _result(name: str, ok: bool, detail: str):
    status = "PASS" if ok else "FAIL"
    print(f"{status} - {name}: {detail}")
    return ok


def _guarded(name: str, fn):
    """Run one check, print which check is in flight, and turn an exception
    into a FAIL result instead of killing every check after it — so one bad
    query doesn't hide the pass/fail status of the rest of the run."""
    print(f"  checking: {name}")
    try:
        return fn()
    except Exception as exc:
        return _result(name, False, f"ERROR - {exc}")


def _table_exists(conn, table: str) -> bool:
    rows = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?",
        [table],
    ).fetchone()
    return rows[0] > 0


def _row_count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _null_rate(conn, table: str, column: str) -> float:
    total, nulls = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN {column} IS NULL OR CAST({column} AS VARCHAR) = '' THEN 1 ELSE 0 END) AS nulls
        FROM {table}
        """
    ).fetchone()
    if total == 0:
        return 1.0
    return nulls / total


def run_fast_checks(conn) -> list[bool]:
    results = []

    results.append(_result("DuckDB file exists", os.path.exists(DB_FILE), DB_FILE))
    if not results[-1]:
        return results

    for table in REQUIRED_TABLES:
        exists = _table_exists(conn, table)
        results.append(
            _result(f"Table exists: {table}", exists, "found" if exists else "missing")
        )
        if exists:
            count = _row_count(conn, table)
            results.append(_result(f"Row count: {table}", count > 0, f"{count} rows"))

    return results


def run_full_checks(conn) -> list[bool]:
    results = []

    if not _table_exists(conn, "deals"):
        results.append(_result("Table exists: deals", False, "missing"))
        return results

    # Uniqueness
    def _check_unique_ids():
        dupes = conn.execute(
            "SELECT COUNT(*) - COUNT(DISTINCT id) FROM deals"
        ).fetchone()[0]
        return _result("Unique deal ids", dupes == 0, f"{dupes} duplicate ids")

    results.append(_guarded("Unique deal ids", _check_unique_ids))

    # Null rate thresholds
    for col in KEY_COLUMNS:
        name = f"Null rate <= {int(NULL_RATE_THRESHOLD * 100)}%: deals.{col}"

        def _check_null_rate(col=col, name=name):
            rate = _null_rate(conn, "deals", col)
            return _result(name, rate <= NULL_RATE_THRESHOLD, f"{rate:.2%} null")

        results.append(_guarded(name, _check_null_rate))

    # Date parsing + ordering
    def _check_date_parse_errors():
        parse_errors = conn.execute(
            """
            SELECT
                SUM(CASE WHEN createdate IS NOT NULL AND CAST(createdate AS VARCHAR) != ''
                          AND try_cast(createdate AS TIMESTAMP) IS NULL THEN 1 ELSE 0 END)
                +
                SUM(CASE WHEN closedate IS NOT NULL AND CAST(closedate AS VARCHAR) != ''
                          AND try_cast(closedate AS TIMESTAMP) IS NULL THEN 1 ELSE 0 END)
                AS parse_errors
            FROM deals
            """
        ).fetchone()[0]
        return _result("Date parse errors", parse_errors == 0, f"{parse_errors} rows")

    results.append(_guarded("Date parse errors", _check_date_parse_errors))

    def _check_date_order():
        invalid_order = conn.execute(
            """
            SELECT COUNT(*)
            FROM deals
            WHERE closedate IS NOT NULL AND CAST(closedate AS VARCHAR) != ''
              AND createdate IS NOT NULL AND CAST(createdate AS VARCHAR) != ''
              AND try_cast(closedate AS TIMESTAMP) IS NOT NULL
              AND try_cast(createdate AS TIMESTAMP) IS NOT NULL
              AND try_cast(closedate AS TIMESTAMP) < try_cast(createdate AS TIMESTAMP)
            """
        ).fetchone()[0]
        return _result(
            "createdate <= closedate", invalid_order == 0, f"{invalid_order} rows"
        )

    results.append(_guarded("createdate <= closedate", _check_date_order))

    # Stage taxonomy coverage — only when dim_stage is materialized (the v2
    # run_pipeline path). On the legacy CI DB (no dim_stage) this is skipped, so
    # it stays a no-op until CI is repointed at run_pipeline; then it auto-fires
    # and catches any stage id that the taxonomy can't resolve (silent 'Unknown').
    if _table_exists(conn, "dim_stage"):
        def _check_deal_stage_coverage():
            deal_misses = conn.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT DISTINCT dealstage FROM deals
                    WHERE dealstage IS NOT NULL AND dealstage != ''
                ) d
                LEFT JOIN dim_stage s ON d.dealstage = s.stage_id
                WHERE s.stage_id IS NULL
                """
            ).fetchone()[0]
            return _result(
                "dim_stage coverage: deals.dealstage",
                deal_misses == 0,
                f"{deal_misses} unresolved stage ids",
            )

        results.append(
            _guarded("dim_stage coverage: deals.dealstage", _check_deal_stage_coverage)
        )

        if _table_exists(conn, "deal_stage_history"):
            def _check_history_stage_coverage():
                hist_misses = conn.execute(
                    """
                    SELECT COUNT(*) FROM (
                        SELECT DISTINCT to_stage_id FROM deal_stage_history
                        WHERE to_stage_id IS NOT NULL AND to_stage_id != ''
                    ) h
                    LEFT JOIN dim_stage s ON h.to_stage_id = s.stage_id
                    WHERE s.stage_id IS NULL
                    """
                ).fetchone()[0]
                return _result(
                    "dim_stage coverage: deal_stage_history.to_stage_id",
                    hist_misses == 0,
                    f"{hist_misses} unresolved stage ids",
                )

            results.append(
                _guarded(
                    "dim_stage coverage: deal_stage_history.to_stage_id",
                    _check_history_stage_coverage,
                )
            )

    # Snapshot freshness
    if _table_exists(conn, "rpt_deals_snapshot"):
        def _check_snapshot_freshness():
            max_snap = conn.execute(
                "SELECT MAX(snapshot_date) FROM rpt_deals_snapshot"
            ).fetchone()[0]
            today = date.today()
            return _result(
                "Snapshot freshness",
                max_snap == today,
                f"latest={max_snap}, today={today}",
            )

        results.append(_guarded("Snapshot freshness", _check_snapshot_freshness))

    return results


def main():
    parser = argparse.ArgumentParser(description="Validate HubSpot DuckDB outputs")
    parser.add_argument(
        "--full", action="store_true", help="Run deep data quality checks"
    )
    args = parser.parse_args()

    if not os.path.exists(DB_FILE):
        _result("DuckDB file exists", False, DB_FILE)
        sys.exit(1)

    conn = duckdb.connect(DB_FILE, read_only=True)
    try:
        results = []
        results.extend(run_fast_checks(conn))
        if args.full:
            results.extend(run_full_checks(conn))
    finally:
        conn.close()

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} checks passed")

    failed = [r for r in results if r is False]
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
