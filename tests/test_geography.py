import duckdb

import core.db
from etl import geography
from run_pipeline import build_stages


def _seed(path):
    con = duckdb.connect(str(path))
    con.execute(
        """
        CREATE TABLE deals (id VARCHAR PRIMARY KEY, company_id VARCHAR);
        CREATE TABLE companies (id VARCHAR PRIMARY KEY, country VARCHAR);
        CREATE TABLE activities (id VARCHAR, deal_id VARCHAR, company_id VARCHAR);

        INSERT INTO companies VALUES
            ('c_direct', ' Viet Nam '),
            ('c_unique', 'USA'),
            ('c_blank', '   '),
            ('c_a', 'Thailand'),
            ('c_b', 'Singapore');

        INSERT INTO deals VALUES
            ('direct', 'c_direct'),
            ('unique', NULL),
            ('ambiguous', NULL),
            ('missing_country', 'c_blank'),
            ('missing_record', 'does-not-exist'),
            ('none', NULL);

        INSERT INTO activities VALUES
            ('a1', 'direct', 'c_b'),
            ('a2', 'unique', 'c_unique'),
            ('a3', 'unique', 'c_unique'),
            ('a4', 'ambiguous', 'c_a'),
            ('a5', 'ambiguous', 'c_b');
        """
    )
    con.close()


def test_geography_stage_order():
    stages = list(build_stages())
    assert stages.index("geography") == stages.index("associations") + 1
    assert stages.index("geography") < stages.index("pipeline")


def test_deal_geography_resolution_normalization_and_coverage(tmp_path, monkeypatch):
    db_path = tmp_path / "geography.duckdb"
    _seed(db_path)
    monkeypatch.setattr(core.db, "DUCKDB_FILE", str(db_path))

    assert geography.run_etl() == 6

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM dim_deal_geography").fetchone()[0] == 6
        assert con.execute(
            "SELECT COUNT(DISTINCT deal_id) FROM dim_deal_geography"
        ).fetchone()[0] == 6

        direct = con.execute(
            """SELECT company_id, country_raw, country, geography_basis,
                      geography_status
               FROM dim_deal_geography WHERE deal_id = 'direct'"""
        ).fetchone()
        assert direct == (
            "c_direct",
            "Viet Nam",
            "Vietnam",
            "Current deal company",
            "Known - direct association",
        )

        unique = con.execute(
            """SELECT company_id, country, geography_basis, geography_status
               FROM dim_deal_geography WHERE deal_id = 'unique'"""
        ).fetchone()
        assert unique == (
            "c_unique",
            "United States",
            "Unique activity company",
            "Known - activity inferred",
        )

        statuses = dict(
            con.execute(
                """SELECT deal_id, geography_status FROM dim_deal_geography
                   WHERE deal_id IN ('ambiguous', 'missing_country',
                                     'missing_record', 'none')"""
            ).fetchall()
        )
        assert statuses == {
            "ambiguous": "Ambiguous activity companies",
            "missing_country": "Company country missing",
            "missing_record": "Company record missing",
            "none": "No company association",
        }

        coverage = con.execute(
            """SELECT total_deals, known_country_deals, unknown_country_deals,
                      country_coverage_pct
               FROM rpt_deal_geography_coverage"""
        ).fetchone()
        assert coverage == (6, 2, 4, 33.3)
    finally:
        con.close()
