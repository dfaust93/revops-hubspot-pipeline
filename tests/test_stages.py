"""
Stage taxonomy tests:
1. Loader validation (malformed YAML rejected)
2. Reconciliation: stages.yml must match v1 core/config.py exactly —
   this is the proof that lets us delete config.py at cutover
3. dim_stage materialization
"""

import os
import sys

import duckdb
import pytest

from revops.config import load_stages, DefinitionsError, UNKNOWN_STAGE_ORDER
from revops.core.models import build_dim_stage

# v1 config import (needs project root on path; raises without HUBSPOT_ACCESS_TOKEN)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HUBSPOT_ACCESS_TOKEN", "test-token")
from core.config import (  # noqa: E402
    PIPELINE_STAGES,
    STAGE_ORDER,
    TERMINAL_STAGES,
    STALLED_STAGES,
)


@pytest.fixture(scope="module")
def taxonomy():
    return load_stages()


# ── Loader validation ─────────────────────────────────────────────────────────

VALID_DOC = """
version: 1
canonical_orders: {{1: first_contact, 7: won, 8: lost}}
pipelines:
  - name: P1
    stages:
      - {{id: "s1", name: Connected, order: 1, class: open}}
      - {{id: "s2", name: Closed Won, order: 7, class: won}}
      - {{id: "s3", name: Closed Lost, order: 8, class: lost}}
      {extra}
"""


def _load_doc(tmp_path, monkeypatch, extra=""):
    import revops.config as cfg
    (tmp_path / "stages.yml").write_text(VALID_DOC.format(extra=extra))
    monkeypatch.setattr(cfg, "DEFINITIONS_DIR", str(tmp_path))
    return cfg.load_stages()


def test_loader_accepts_valid_doc(tmp_path, monkeypatch):
    tax = _load_doc(tmp_path, monkeypatch)
    assert len(tax.pipelines["P1"]) == 3


def test_loader_rejects_duplicate_stage_id_across_pipelines(tmp_path, monkeypatch):
    import revops.config as cfg
    doc = VALID_DOC.format(extra="") + (
        "  - name: P2\n"
        "    stages:\n"
        '      - {id: "s1", name: Other, order: 1, class: open}\n'
        '      - {id: "s9", name: Won, order: 7, class: won}\n'
        '      - {id: "s10", name: Lost, order: 8, class: lost}\n'
    )
    (tmp_path / "stages.yml").write_text(doc)
    monkeypatch.setattr(cfg, "DEFINITIONS_DIR", str(tmp_path))
    with pytest.raises(DefinitionsError, match="globally unique"):
        cfg.load_stages()


def test_loader_rejects_live_stage_without_order(tmp_path, monkeypatch):
    with pytest.raises(DefinitionsError, match="canonical order"):
        _load_doc(tmp_path, monkeypatch,
                  extra='- {id: "s4", name: Limbo, order: null, class: open}')


def test_loader_allows_legacy_stage_without_order(tmp_path, monkeypatch):
    tax = _load_doc(tmp_path, monkeypatch,
                    extra='- {id: "s4", name: Old (legacy), order: null, class: open, legacy: true}')
    stage = next(s for s in tax.pipelines["P1"] if s.id == "s4")
    assert stage.effective_order == UNKNOWN_STAGE_ORDER


def test_loader_rejects_order_not_in_canonical(tmp_path, monkeypatch):
    with pytest.raises(DefinitionsError, match="not in canonical_orders"):
        _load_doc(tmp_path, monkeypatch,
                  extra='- {id: "s4", name: Odd, order: 42, class: open}')


def test_loader_rejects_pipeline_without_won_lost(tmp_path, monkeypatch):
    import revops.config as cfg
    doc = (
        "version: 1\n"
        "canonical_orders: {1: first_contact}\n"
        "pipelines:\n"
        "  - name: P1\n"
        "    stages:\n"
        '      - {id: "s1", name: Connected, order: 1, class: open}\n'
    )
    (tmp_path / "stages.yml").write_text(doc)
    monkeypatch.setattr(cfg, "DEFINITIONS_DIR", str(tmp_path))
    with pytest.raises(DefinitionsError, match="won and lost"):
        cfg.load_stages()


def test_loader_rejects_bad_class(tmp_path, monkeypatch):
    with pytest.raises(DefinitionsError, match="invalid class"):
        _load_doc(tmp_path, monkeypatch,
                  extra='- {id: "s4", name: X, order: 1, class: zombie}')


# ── Reconciliation ───────────────────────────────────────────────────────────
# stages.yml is now a superset of v1: live pipelines from the HubSpot API
# (portal was restructured — renames + 3 new pipelines) plus every historical
# config.py stage id as legacy. The invariant that matters for cutover is
# resolvability: every id v1 could resolve, v2 can too.

def test_every_v1_stage_id_still_resolves(taxonomy):
    for pipeline, stages in PIPELINE_STAGES.items():
        for sid, name in stages.items():
            assert taxonomy.stage_by_id(sid) is not None, (
                f"stage {sid} ({name}, v1 pipeline '{pipeline}') missing from stages.yml"
            )


def test_yml_is_superset_of_v1(taxonomy):
    v1_ids = {sid for stages in PIPELINE_STAGES.values() for sid in stages}
    yml_ids = {s.id for _, s in taxonomy.all_stages()}
    missing = v1_ids - yml_ids
    assert not missing, f"v1 ids dropped: {missing}"
    # new ids must come from live pipelines or known deleted groups
    assert len(yml_ids) > len(v1_ids)


def test_live_pipelines_present(taxonomy):
    """The 9 pipelines currently in the HubSpot portal must all exist."""
    expected = {
        "Vantage", "Pulse", "Beta", "Apex Scoring", "Custom AI Scoring",
        "Custom Projects", "ScoreCard", "Vantage PMF", "Testing Bant",
    }
    live = {p for p, stages in taxonomy.pipelines.items()
            if any(not s.legacy for s in stages)}
    assert live == expected


def test_orders_match_v1_stage_order(taxonomy):
    for _, stage in taxonomy.all_stages():
        if stage.name in STAGE_ORDER:
            assert stage.order == STAGE_ORDER[stage.name], (
                f"'{stage.name}': order {stage.order} != v1 {STAGE_ORDER[stage.name]}"
            )


def test_terminal_classification_matches_v1(taxonomy):
    for _, stage in taxonomy.all_stages():
        if stage.name in TERMINAL_STAGES:
            assert stage.is_terminal, f"'{stage.name}' should be terminal"
        if stage.name in STALLED_STAGES:
            assert stage.cls == "stalled", f"'{stage.name}' should be stalled"


def test_won_lost_classes_match_ilike_semantics(taxonomy):
    """class must reproduce v1's ILIKE '%won%'/'%lost%' for every stage —
    the invariant that makes JOIN dim_stage a drop-in replacement."""
    for _, stage in taxonomy.all_stages():
        low = stage.name.lower()
        assert stage.cls == "won" if "won" in low else stage.cls != "won"
        assert stage.cls == "lost" if "lost" in low else stage.cls != "lost"


# ── dim_stage materialization ─────────────────────────────────────────────────

def test_build_dim_stage(taxonomy):
    con = duckdb.connect(":memory:")
    n = build_dim_stage(con, taxonomy)
    assert n == len(taxonomy.all_stages())

    # spot-check classification flags
    row = con.execute(
        "SELECT canonical_order, class, is_won, is_terminal, is_legacy "
        "FROM dim_stage WHERE stage_id = '2881696477'"  # Testing Bant Closed Won
    ).fetchone()
    assert row == (7, "won", True, True, False)

    row = con.execute(
        "SELECT canonical_order, is_legacy FROM dim_stage WHERE stage_id = '51473331'"
    ).fetchone()  # Follow Up (legacy) — no inferable order
    assert row == (UNKNOWN_STAGE_ORDER, True)

    # rebuild is idempotent (CREATE OR REPLACE)
    assert build_dim_stage(con, taxonomy) == n
    con.close()


@pytest.mark.live
def test_every_live_deal_stage_resolves(taxonomy):
    """Every stage_id on a real deal must exist in the taxonomy, so the
    analytics join `dim_stage ON deals.dealstage = stage_id` is total. Guards the
    65-deal coverage gap (audit/plan.md) from silently reopening — if HubSpot adds
    a stage, stages.yml must gain it before classification can drift back to NULL."""
    live_db = os.path.join(ROOT, "hubspot_deals.duckdb")
    if not os.path.exists(live_db):
        pytest.skip("live DuckDB not present")
    con = duckdb.connect(live_db, read_only=True)
    try:
        stage_ids = [
            r[0]
            for r in con.execute(
                "SELECT DISTINCT dealstage FROM deals WHERE dealstage IS NOT NULL"
            ).fetchall()
        ]
    finally:
        con.close()
    missing = sorted(sid for sid in stage_ids if taxonomy.stage_by_id(sid) is None)
    assert not missing, f"deal stage_ids absent from stages.yml: {missing}"
