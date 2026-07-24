"""
CLI: python -m revops.quality [--strict] [--db PATH] [--report PATH]

Runs all enabled DQ checks against the DuckDB database, writes
dq_check_results (append-only) + dq_deal_flags (replaced), renders the
markdown scorecard, and prints a console summary.

--strict: exit non-zero if any gated error-severity check fails.
"""

import argparse
import os
import sys

import duckdb

from revops.config import load_quality_checks
from revops.quality.checks import run_checks, build_deal_flags
from revops.quality.scorecard import render_markdown, render_console

DEFAULT_DB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "hubspot_deals.duckdb",
)
DEFAULT_REPORT = os.path.join(os.path.dirname(DEFAULT_DB), "reports", "dq_scorecard.md")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="revops.quality")
    parser.add_argument("--strict", action="store_true",
                        help="exit non-zero when a gated error-level check fails")
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--report", default=DEFAULT_REPORT)
    args = parser.parse_args(argv)

    print("\n=== Data Quality ===")
    checks = load_quality_checks()
    con = duckdb.connect(args.db)
    try:
        results = run_checks(con, checks)
        build_deal_flags(con, checks)
        report = render_markdown(con, results)
    finally:
        con.close()

    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w") as f:
        f.write(report)

    print(render_console(results))
    print(f"  Scorecard: {args.report}")

    gated_failures = [
        r for r in results
        if r["status"] in ("fail", "broken") and r["gate"] and r["severity"] == "error"
    ]
    if args.strict and gated_failures:
        print(f"  STRICT: {len(gated_failures)} gated check(s) failing — exiting non-zero")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
