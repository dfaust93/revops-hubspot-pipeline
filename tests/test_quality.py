"""
DQ check tests against the synthetic fixture (see conftest.py for the
seeded edge cases each check should catch).
"""

import pytest

from revops.config import load_quality_checks, DefinitionsError
from revops.quality.checks import CHECKS, run_checks, build_deal_flags
from revops.quality.scorecard import overall_grade, render_markdown


@pytest.fixture(scope="module")
def checks():
    return load_quality_checks()


@pytest.fixture()
def results_by_id(db, checks):
    results = run_checks(db, checks)
    return {r["check_id"]: r for r in results}


# ── Loader ────────────────────────────────────────────────────────────────────

def test_all_yaml_checks_have_implementations(checks):
    missing = [c.id for c in checks if c.id not in CHECKS]
    assert not missing, f"YAML checks without implementation: {missing}"


def test_loader_rejects_bad_severity(tmp_path, monkeypatch):
    import revops.config as cfg
    bad = tmp_path / "quality_checks.yml"
    bad.write_text(
        "version: 1\nchecks:\n"
        "  - {id: x, entity: deal, scope: open, severity: critical,\n"
        "     description: d, threshold: {max_fail_pct: 5}}\n"
    )
    monkeypatch.setattr(cfg, "DEFINITIONS_DIR", str(tmp_path))
    with pytest.raises(DefinitionsError, match="invalid severity"):
        cfg.load_quality_checks()


def test_loader_rejects_duplicate_ids(tmp_path, monkeypatch):
    import revops.config as cfg
    bad = tmp_path / "quality_checks.yml"
    check = ("  - {id: x, entity: deal, scope: open, severity: warn,\n"
             "     description: d, threshold: {max_fail_pct: 5}}\n")
    bad.write_text(f"version: 1\nchecks:\n{check}{check}")
    monkeypatch.setattr(cfg, "DEFINITIONS_DIR", str(tmp_path))
    with pytest.raises(DefinitionsError, match="duplicate"):
        cfg.load_quality_checks()


def test_loader_rejects_missing_threshold(tmp_path, monkeypatch):
    import revops.config as cfg
    bad = tmp_path / "quality_checks.yml"
    bad.write_text(
        "version: 1\nchecks:\n"
        "  - {id: x, entity: deal, scope: open, severity: warn, description: d}\n"
    )
    monkeypatch.setattr(cfg, "DEFINITIONS_DIR", str(tmp_path))
    with pytest.raises(DefinitionsError, match="max_fail_pct"):
        cfg.load_quality_checks()


# ── Individual checks: each seeded edge case is caught ───────────────────────

EXPECTED_FAILING = {
    # check_id: (expected failing ids)
    "deal_missing_amount": {"d02", "d03"},
    "deal_close_date_past": {"d04"},
    "deal_close_date_missing": {"d05"},
    "deal_unassigned_owner": {"d06"},
    "deal_no_company": {"d07"},
    "deal_missing_probability": {"d08"},
    "deal_in_legacy_stage": {"d09"},
    "deal_currency_mixed_pipeline": {"pulse TH"},
    "deal_terminal_no_closedate": {"d13"},
    "deal_won_flag_mismatch": {"d14"},
    "history_current_stage_mismatch": {"d16"},
    "history_overlapping_intervals": {"d17"},
    "history_negative_dwell": {"d18"},
    "company_duplicate_domain": {"c2", "c3"},
    "company_duplicate_name": {"c4", "c5"},
    "deal_stale_unmodified": {"d19"},
}


@pytest.mark.parametrize("check_id,expected", sorted(EXPECTED_FAILING.items()))
def test_check_catches_seeded_case(db, checks, check_id, expected):
    check = next(c for c in checks if c.id == check_id)
    total, failing = CHECKS[check_id](db, check)
    assert set(failing) == expected
    assert total > 0


def test_deal_currency_missing_catches_seed(db, checks):
    check = next(c for c in checks if c.id == "deal_currency_missing")
    total, failing = CHECKS["deal_currency_missing"](db, check)
    assert "d10" in failing  # d02/d03 have no amount so are excluded by design
    assert "d02" not in failing


def test_history_missing_catches_deals_without_history(db, checks):
    check = next(c for c in checks if c.id == "history_missing")
    total, failing = CHECKS["history_missing"](db, check)
    # every open seeded deal without history rows; d01/d16/d17/d18 have history
    assert "d15" in failing
    assert "d01" not in failing


# ── Runner + persistence ─────────────────────────────────────────────────────

def test_run_checks_persists_results(db, checks):
    results = run_checks(db, checks)
    assert len(results) == len([c for c in checks if c.enabled])
    n = db.execute("SELECT COUNT(*) FROM dq_check_results").fetchone()[0]
    assert n == len(results)
    # sample_ids capped at 10
    assert all(len(r["sample_ids"]) <= 10 for r in results)


def test_zero_threshold_checks_fail_on_any_finding(results_by_id):
    assert results_by_id["deal_won_flag_mismatch"]["status"] == "fail"
    assert results_by_id["history_negative_dwell"]["status"] == "fail"


def test_deal_flags_metric_grade(db, checks):
    run_checks(db, checks)
    build_deal_flags(db, checks)
    flags = dict(
        db.execute("SELECT deal_id, is_metric_grade FROM dq_deal_flags").fetchall()
    )
    assert flags["d01"] is True          # healthy
    assert flags["d20"] is True          # healthy won
    assert flags["d02"] is False         # missing amount
    assert flags["d04"] is False         # past close date
    assert flags["d09"] is False         # legacy stage
    assert flags["d14"] is False         # flag mismatch
    assert flags["d16"] is False         # history mismatch
    assert flags["d18"] is False         # negative dwell


# ── Scorecard ─────────────────────────────────────────────────────────────────

def test_overall_grade_bounds(db, checks):
    results = run_checks(db, checks)
    score, grade = overall_grade(results)
    assert 0 <= score <= 100
    assert grade in {"A", "A-", "B+", "B", "B-", "C", "D", "F"}


def test_scorecard_renders(db, checks):
    results = run_checks(db, checks)
    build_deal_flags(db, checks)
    md = render_markdown(db, results)
    assert "# Data Quality Scorecard" in md
    assert "Fix-first deals" in md
    assert "deal_missing_amount" in md
