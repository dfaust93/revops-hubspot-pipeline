#!/usr/bin/env python3
"""
CLI entry point for the full HubSpot pipeline.

Usage:
  python run_pipeline.py           # incremental
  python run_pipeline.py --full    # full refresh
  python run_pipeline.py --skip-history   # skip stage history backfill
  python run_pipeline.py --only deals     # run single stage

Stages (in order):
  dim_stage → dim_pipeline → owners → deals → activities → companies → contacts →
  associations → geography → activity_attribution → stage_history → normalize →
  quality → pipeline → velocity → progression → lifecycle
"""

import sys
import os
import time
from datetime import datetime

# Ensure the project root (v1 modules) and src/ (revops package) are on the path
ROOT = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, os.path.join(ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _banner(text: str):
    print(f"\n{'=' * 60}")
    print(f"  {text}")
    print(f"{'=' * 60}")


def _build_dim_stage():
    """Materialize dim_stage from definitions/stages.yml (first pipeline step).

    get_conn() is a context manager that commits + closes on exit, so the table
    persists to the DuckDB file for every downstream stage to JOIN against.
    """
    from revops.config import load_stages
    from revops.core.models import build_dim_stage
    from core.db import get_conn

    with get_conn() as con:
        n = build_dim_stage(con, load_stages())
    print(f"\n=== dim_stage ===\n  {n} rows from definitions/stages.yml")


def _build_dim_pipeline():
    """Materialize dim_pipeline (live pipelines) from definitions/pipelines.yml."""
    from revops.config import load_pipelines, load_stages
    from revops.core.models import build_dim_pipeline
    from core.db import get_conn

    with get_conn() as con:
        n = build_dim_pipeline(con, load_pipelines(), load_stages())
    print(f"\n=== dim_pipeline ===\n  {n} live pipelines from definitions/pipelines.yml")


def _normalize():
    """Normalize deals in-place, AFTER load and BEFORE quality/analytics read them:
    (a) overwrite stale HubSpot pipeline labels + won/loss/closed flags from
        dim_stage (stage_id is authoritative; folds deleted/renamed pipelines onto
        their live successor), and
    (b) FX-convert any non-USD deal `amount` to a USD equivalent so a pipeline
        never mixes currencies in a money sum.
    Idempotent: (a) is a deterministic overwrite; (b) only touches rows whose
    deal_currency is still non-USD and a rate exists, preserving the raw value
    once in amount_original/currency_original so re-runs cannot double-divide."""
    from core.db import get_conn
    from revops.config import load_fx_rates

    fx = load_fx_rates()["rates"]

    with get_conn() as con:
        con.execute(
            "UPDATE deals SET pipeline = s.pipeline FROM dim_stage s "
            "WHERE deals.dealstage = s.stage_id"
        )
        # is_won/is_loss/is_closed are the single-source-of-truth dim flags, not
        # name-matched in etl/deals.py — set them here from dim_stage by stage_id.
        con.execute(
            "UPDATE deals SET is_won = s.is_won, is_loss = s.is_lost, "
            "is_closed = (s.is_won OR s.is_lost) FROM dim_stage s "
            "WHERE deals.dealstage = s.stage_id"
        )
        con.execute(
            "UPDATE deal_stage_history SET pipeline = s.pipeline FROM dim_stage s "
            "WHERE deal_stage_history.to_stage_id = s.stage_id"
        )
        converted = _fx_normalize(con, fx)

    print("\n=== normalize ===\n  deals (pipeline + won/loss/closed flags) + "
          "deal_stage_history pipeline set from dim_stage")
    print(f"  FX: {converted} non-USD deal(s) converted to USD "
          f"({', '.join(fx) or 'no rates configured'})")


def _fx_normalize(con, rates: dict) -> int:
    """Convert non-USD deal `amount` to a USD equivalent, in place, on `con`.

    Per configured currency: preserve the raw amount+currency once (guarded by
    `amount_original IS NULL` so re-runs cannot double-divide), then divide
    `amount` by the units-per-USD rate and relabel `deal_currency='USD'`. A
    non-USD deal whose currency has NO configured rate is left untouched on
    purpose so `deal_currency_mixed_pipeline` fails loud. `hs_forecast_amount`
    needs no arithmetic — it is already HubSpot home-currency (USD); the relabel
    alone lets the `hs_forecast_amount_usd` CASE in analytics/pipeline.py include
    it. Returns the number of deals converted. Idempotent."""
    converted = 0
    for ccy, rate in rates.items():
        con.execute(
            "UPDATE deals SET amount_original = amount, "
            "currency_original = deal_currency "
            "WHERE UPPER(TRIM(deal_currency)) = ? AND amount_original IS NULL",
            [ccy],
        )
        n = con.execute(
            "UPDATE deals SET amount = amount / ?, deal_currency = 'USD' "
            "WHERE UPPER(TRIM(deal_currency)) = ?",
            [rate, ccy],
        ).fetchone()
        converted += (n[0] if n else 0) or 0
    return converted


def _run_quality():
    """Run data-quality checks in --strict mode and raise if a gated,
    error-severity check fails, so the pipeline (and the Airflow task) surfaces a
    non-zero status instead of silently continuing on corrupt data."""
    from revops.quality.__main__ import main

    if main(["--strict"]) != 0:
        raise RuntimeError("data-quality gate failed (a gated error-severity check)")


def build_stages(full_refresh=False):
    """Ordered {name: callable} of every pipeline stage — the single source of
    truth for stage set + order. Both the CLI (run) and the Airflow DAG
    (dags/daily.py) consume this so the two orchestrators cannot drift."""
    return {
        "dim_stage": _build_dim_stage,
        "dim_pipeline": _build_dim_pipeline,
        "owners": lambda: __import__("etl.owners", fromlist=["run_etl"]).run_etl(),
        "deals": lambda: __import__("etl.deals", fromlist=["run_etl"]).run_etl(
            full_refresh
        ),
        "activities": lambda: __import__(
            "etl.activities", fromlist=["run_etl"]
        ).run_etl(full_refresh),
        "companies": lambda: __import__("etl.companies", fromlist=["run_etl"]).run_etl(
            full_refresh
        ),
        "contacts": lambda: __import__("etl.contacts", fromlist=["run_etl"]).run_etl(
            full_refresh
        ),
        "associations": lambda: __import__(
            "etl.associations", fromlist=["run_etl"]
        ).run_etl(),
        "geography": lambda: __import__(
            "etl.geography", fromlist=["run_etl"]
        ).run_etl(),
        # Attribution must run AFTER associations + geography populate
        # deals.company_id / contacts.company_id — its company-fallback paths join on
        # those columns. Running it inside the activities stage (before associations)
        # left the COMPANY_SINGLE/CONTACT_COMPANY_SINGLE tiers resolving nothing on
        # cold/CI runs. It must also precede pipeline/progression/lifecycle, which
        # read activity_deal_attribution.
        "activity_attribution": lambda: __import__(
            "etl.activities", fromlist=["build_activity_deal_attribution"]
        ).build_activity_deal_attribution(),
        # stage_history must run before the analytics builders + quality checks
        # that read deal_stage_history (bottleneck/conversion, dwell, days-in-stage,
        # DQ history checks) — otherwise they read the previous run's snapshot.
        "stage_history": lambda: __import__(
            "etl.stage_history", fromlist=["run_etl"]
        ).run_etl(full_refresh),
        # normalize pipeline labels from dim_stage AFTER deals + history load,
        # BEFORE quality/analytics read them.
        "normalize": _normalize,
        "quality": _run_quality,
        "pipeline": lambda: __import__(
            "analytics.pipeline", fromlist=["run_etl"]
        ).run_etl(),
        # velocity must run BEFORE progression: velocity CREATEs
        # mv_stage_velocity_benchmarks, which progression LEFT JOINs. On a cold
        # DB (every CI run is a fresh checkout with no prior .duckdb) the table
        # would not yet exist if progression ran first → "Table ... does not
        # exist". velocity reads only deals/deal_stage_history/dim_stage/
        # activities, so it has no reverse dependency on progression.
        "velocity": lambda: __import__(
            "analytics.velocity", fromlist=["run_etl"]
        ).run_etl(),
        "progression": lambda: __import__(
            "analytics.progression", fromlist=["run_etl"]
        ).run_etl(),
        "lifecycle": lambda: __import__(
            "analytics.lifecycle", fromlist=["run_etl"]
        ).run_etl(),
    }


def run(full_refresh=False, skip_history=False, only=None):
    start = time.time()
    _banner(f"HubSpot Pipeline {'(full refresh)' if full_refresh else '(incremental)'}")
    print(f"  Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    stages = build_stages(full_refresh)

    run_stages = {only: stages[only]} if only and only in stages else stages

    errors = []
    for name, fn in run_stages.items():
        if skip_history and name == "stage_history":
            print(f"\n  [SKIP] {name}")
            continue
        try:
            fn()
        except Exception as e:
            print(f"\n  [ERROR] {name}: {e}")
            errors.append((name, str(e)))

    elapsed = time.time() - start
    _banner(f"Pipeline complete in {elapsed:.1f}s")
    if errors:
        print(f"  {len(errors)} stage(s) failed:")
        for name, msg in errors:
            print(f"    - {name}: {msg}")
        sys.exit(1)
    else:
        print("  All stages completed successfully.")


if __name__ == "__main__":
    full = "--full" in sys.argv
    skip_h = "--skip-history" in sys.argv
    only_v = None
    if "--only" in sys.argv:
        idx = sys.argv.index("--only")
        if idx + 1 < len(sys.argv):
            only_v = sys.argv[idx + 1]

    run(full_refresh=full, skip_history=skip_h, only=only_v)
