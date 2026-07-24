"""Pipeline consolidation + dim_pipeline tests.

Guards the fold: deleted/renamed pipelines folded into a live successor (or the
Archived bucket), no (deleted) groups left, dim_pipeline = live pipelines only,
and live deal/history rows resolve to a non-deleted pipeline.
"""

import os
import sys

import duckdb
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HUBSPOT_ACCESS_TOKEN", "test-token")

from revops.config import load_pipelines, load_stages  # noqa: E402
from revops.core.models import build_dim_pipeline  # noqa: E402


def test_no_deleted_groups_remain():
    tax = load_stages()
    deleted = [p for p in tax.pipelines if "(deleted)" in p]
    assert not deleted, f"(deleted) pipeline groups still in stages.yml: {deleted}"


def test_consolidation_targets_resolve():
    cfg = load_pipelines()
    tax = load_stages()
    valid = set(tax.pipelines.keys())  # includes 'Archived'
    for src, tgt in cfg.consolidation.items():
        assert tgt in valid, f"consolidation target '{tgt}' missing from stages.yml"
        assert src not in cfg.live_names, f"consolidated source '{src}' is still live"


def test_build_dim_pipeline_live_only():
    cfg = load_pipelines()
    tax = load_stages()
    con = duckdb.connect(":memory:")
    n = build_dim_pipeline(con, cfg, tax)
    assert n == len(cfg.pipelines) == 9
    names = {r[0] for r in con.execute("SELECT pipeline_name FROM dim_pipeline").fetchall()}
    assert "Archived" not in names
    counts = [r[0] for r in con.execute("SELECT stage_count FROM dim_pipeline").fetchall()]
    assert all(c > 0 for c in counts)
    con.close()


@pytest.mark.live
def test_deals_and_history_have_no_deleted_pipeline():
    live_db = os.path.join(ROOT, "hubspot_deals.duckdb")
    if not os.path.exists(live_db):
        pytest.skip("live DuckDB not present")
    con = duckdb.connect(live_db, read_only=True)
    try:
        for tbl in ("deals", "deal_stage_history"):
            n = con.execute(
                f"SELECT COUNT(*) FROM {tbl} WHERE pipeline LIKE '%(deleted)%'"
            ).fetchone()[0]
            assert n == 0, f"{tbl} still has {n} (deleted)-pipeline rows — run normalize"
        # history must still resolve 100% after the fold
        unresolved = con.execute(
            "SELECT COUNT(*) FROM deal_stage_history h "
            "LEFT JOIN dim_stage s ON h.to_stage_id = s.stage_id WHERE s.stage_id IS NULL"
        ).fetchone()[0]
        assert unresolved == 0
    finally:
        con.close()
