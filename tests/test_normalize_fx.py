"""
FX currency-normalization tests for the pipeline `normalize` stage.

Exercises run_pipeline._fx_normalize against the synthetic conftest fixture:
a rated non-USD deal is converted to USD (raw preserved), an un-rated currency
is left untouched so deal_currency_mixed_pipeline fails loud, and re-running is
idempotent (no double-division).
"""

import os
import sys

# run_pipeline lives at the repo root, which is not on the test path (only src/
# is, via the editable install). Add it so the stage helper is importable.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from run_pipeline import _fx_normalize  # noqa: E402
from revops.config import load_quality_checks  # noqa: E402
from revops.quality.checks import CHECKS  # noqa: E402

# Keys upper-cased, matching what load_fx_rates() returns.
RATES = {"THB": 35.0, "IDR": 16230.0}


def _prep(db):
    """Add the raw-preservation columns (real DDL adds these via core/db.py) and
    seed an open deal in an un-rated currency that shares a USD pipeline."""
    db.execute("ALTER TABLE deals ADD COLUMN IF NOT EXISTS amount_original DOUBLE")
    db.execute("ALTER TABLE deals ADD COLUMN IF NOT EXISTS currency_original VARCHAR")
    db.execute(
        "INSERT INTO deals (id, dealname, amount, dealstage, dealstage_name, "
        "pipeline, deal_currency, is_won, is_closed, is_loss) "
        "VALUES ('d22', 'Unrated EUR', 5000, 'st-demo', 'Demo Presented', "
        "'Vantage PH', 'EUR', FALSE, FALSE, FALSE)"
    )


def test_fx_converts_rated_currency(db):
    _prep(db)
    n = _fx_normalize(db, RATES)
    amount, cur, amt_orig, cur_orig = db.execute(
        "SELECT amount, deal_currency, amount_original, currency_original "
        "FROM deals WHERE id = 'd11'"
    ).fetchone()
    assert cur == "USD"                      # relabelled
    assert amt_orig == 10000.0               # raw amount preserved
    assert cur_orig == "THB"                 # raw currency preserved
    assert abs(amount - 10000.0 / 35.0) < 1e-9  # divided by the units-per-USD rate
    assert n >= 1


def test_unrated_currency_left_untouched_fails_loud(db):
    _prep(db)
    _fx_normalize(db, RATES)
    cur, amt_orig = db.execute(
        "SELECT deal_currency, amount_original FROM deals WHERE id = 'd22'"
    ).fetchone()
    assert cur == "EUR"          # no rate → not converted
    assert amt_orig is None      # not touched

    check = next(c for c in load_quality_checks() if c.id == "deal_currency_mixed_pipeline")
    _total, failing = CHECKS["deal_currency_mixed_pipeline"](db, check)
    assert "pulse TH" not in failing   # rated THB converted → pipeline now single-currency
    assert "Vantage PH" in failing      # un-rated EUR beside USD → still mixed, fails loud


def test_idempotent_no_double_divide(db):
    _prep(db)
    _fx_normalize(db, RATES)
    first = db.execute(
        "SELECT amount, amount_original, deal_currency FROM deals WHERE id = 'd11'"
    ).fetchone()
    _fx_normalize(db, RATES)
    second = db.execute(
        "SELECT amount, amount_original, deal_currency FROM deals WHERE id = 'd11'"
    ).fetchone()
    assert first == second
