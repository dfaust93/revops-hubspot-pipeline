"""Smoke test: the synthetic fixture loads and contains the expected edge cases."""


def test_fixture_seeds_all_entities(db):
    assert db.execute("SELECT COUNT(*) FROM deals").fetchone()[0] == 21
    assert db.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 5
    assert db.execute("SELECT COUNT(*) FROM deal_stage_history").fetchone()[0] == 8
    assert db.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1


def test_fixture_edge_cases_present(db):
    assert db.execute(
        "SELECT COUNT(*) FROM deals WHERE amount IS NULL"
    ).fetchone()[0] == 1
    assert db.execute(
        "SELECT COUNT(*) FROM deals WHERE deal_owner IS NULL"
    ).fetchone()[0] == 1
    # duplicate company domain
    assert db.execute(
        "SELECT COUNT(*) FROM (SELECT domain FROM companies "
        "GROUP BY domain HAVING COUNT(*) > 1)"
    ).fetchone()[0] == 1
