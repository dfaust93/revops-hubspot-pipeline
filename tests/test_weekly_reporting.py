from datetime import datetime, timezone

import duckdb

import core.db
from analytics import progression
from etl import stage_history as stage_history_etl
from etl.associations import _parse_association_results
from etl import geography
from etl.stage_history import _amount_effective_at, reconstruct_stage_history


def _seed_weekly_db(path):
    con = duckdb.connect(str(path))
    con.execute("""
        CREATE TABLE deals (
            id VARCHAR PRIMARY KEY, dealname VARCHAR, pipeline VARCHAR,
            deal_owner VARCHAR, deal_currency VARCHAR, amount DOUBLE,
            company_id VARCHAR, dealstage_name VARCHAR, dealstage VARCHAR,
            createdate TIMESTAMP, closedate TIMESTAMP, probability DOUBLE,
            hs_forecast_amount DOUBLE
        );
        CREATE TABLE companies (id VARCHAR PRIMARY KEY, country VARCHAR, city VARCHAR);
        CREATE TABLE activities (
            id VARCHAR PRIMARY KEY, activity_type VARCHAR, activity_created_at TIMESTAMP,
            hs_timestamp TIMESTAMP, subject VARCHAR, outcome VARCHAR, meeting_start TIMESTAMP,
            deal_id VARCHAR, company_id VARCHAR
        );
        CREATE TABLE deal_stage_history (
            deal_id VARCHAR, dealname VARCHAR, pipeline VARCHAR, from_stage_name VARCHAR,
            to_stage_name VARCHAR, direction VARCHAR, entered_at TIMESTAMP,
            amount_at_change_usd DOUBLE, to_stage_id VARCHAR
        );
        CREATE TABLE dim_pipeline (
            pipeline_name VARCHAR, hubspot_id VARCHAR, display_name VARCHAR,
            is_live BOOLEAN, stage_count INTEGER, computed_at TIMESTAMP
        );
        CREATE TABLE dim_stage (
            stage_id VARCHAR, is_won BOOLEAN, is_lost BOOLEAN,
            is_open BOOLEAN, is_stalled BOOLEAN
        );
    """)
    con.execute("INSERT INTO dim_pipeline VALUES ('P1', 'p1', 'P1', TRUE, 2, NOW())")
    con.execute("""INSERT INTO dim_stage VALUES
        ('st-new', FALSE, FALSE, TRUE, FALSE),
        ('st-qualified', FALSE, FALSE, TRUE, FALSE)
    """)
    con.execute("INSERT INTO companies VALUES ('c1', 'Singapore', 'Singapore')")
    con.execute("""INSERT INTO deals VALUES
        ('d1', 'Deal one', 'P1', 'o1', 'USD', 150, 'c1', 'Qualified', 'st-qualified',
         '2026-01-01 09:00:00', '2026-08-31 00:00:00', 50, 150)
    """)
    con.execute("""
        INSERT INTO deal_stage_history VALUES
        ('d1', 'Deal one', 'P1', NULL, 'New', 'INITIAL', '2026-01-01 09:00:00', 90, 'st-new'),
        ('d1', 'Deal one', 'P1', 'New', 'Qualified', 'FORWARD', '2026-01-02 09:00:00', 100, 'st-qualified')
    """)
    con.execute("""
        INSERT INTO activities VALUES
        ('a1', 'calls', '2026-01-02 10:00:00', '2026-01-02 10:00:00', 'Call', NULL, NULL, 'd1', 'c1'),
        ('a2', 'meetings', '2026-01-01 08:00:00', '2026-01-03 09:00:00', 'Meeting', 'COMPLETED', '2026-01-03 09:00:00', 'd1', 'c1'),
        ('a3', 'notes', '2026-01-03 08:00:00', '2026-01-03 08:00:00', 'Unlinked note', NULL, NULL, NULL, NULL),
        ('a4', 'calls', '2026-11-01 08:00:00', '2026-11-01 08:00:00', 'Future', NULL, NULL, 'd1', 'c1'),
        ('a5', 'meetings', '2026-01-01 08:00:00', '2026-01-04 09:00:00', 'Canceled', 'CANCELED', '2026-01-04 09:00:00', 'd1', 'c1'),
        ('a6', 'meetings', '2026-01-01 08:00:00', '2026-01-04 10:00:00', 'No outcome', NULL, '2026-01-04 10:00:00', 'd1', 'c1'),
        ('a7', 'meetings', '2026-01-01 08:00:00', '2026-01-04 11:00:00', 'Rescheduled', 'RESCHEDULED', '2026-01-04 11:00:00', 'd1', 'c1')
    """)
    con.close()


def test_amount_effective_at_and_currency_quarantine():
    history = [
        {"timestamp": "2026-01-01T00:00:00Z", "value": "100"},
        {"timestamp": "2026-01-10T00:00:00Z", "value": "200"},
    ]
    at = datetime(2026, 1, 5, tzinfo=timezone.utc)
    assert _amount_effective_at(history, at) == 100
    assert _amount_effective_at(history, datetime(2025, 1, 1, tzinfo=timezone.utc)) is None

    rows = reconstruct_stage_history(
        "d1", "P1",
        [
            {"timestamp": "2026-01-02T00:00:00Z", "value": "st-meeting"},
            {"timestamp": "2026-01-05T00:00:00Z", "value": "st-demo"},
        ],
        history,
        "USD",
    )
    assert rows[1]["amount_at_change"] == 100
    assert rows[1]["amount_at_change_usd"] == 100
    assert rows[0]["entered_at"] == datetime(2026, 1, 2)
    assert rows[0]["entered_at"].tzinfo is None


def test_parse_v4_association_response():
    payload = {
        "results": [
            {"from": {"id": "d1"}, "to": [{"toObjectId": "c1"}]},
            {"from": {"id": "d2"}, "to": []},
        ]
    }
    assert _parse_association_results(payload) == {"d1": "c1"}


def test_successful_full_history_refresh_uses_authoritative_replacement(monkeypatch):
    captured = {}
    monkeypatch.setattr(stage_history_etl, "get_watermark", lambda _: None)
    monkeypatch.setattr(
        stage_history_etl,
        "_get_deals_modified_since",
        lambda _: [{
            "id": "d1",
            "properties": {
                "pipeline": "P1",
                "dealstage": "st-meeting",
                "dealname": "Deal one",
                "deal_currency_code": "USD",
            },
        }],
    )
    monkeypatch.setattr(
        stage_history_etl,
        "_get_deal_history",
        lambda _: {
            "dealstage": [{"timestamp": "2026-01-02T00:00:00Z", "value": "st-meeting"}],
            "amount": [{"timestamp": "2026-01-01T00:00:00Z", "value": "100"}],
        },
    )
    monkeypatch.setattr(stage_history_etl.time, "sleep", lambda _: None)
    monkeypatch.setattr(stage_history_etl, "set_watermark", lambda _: None)
    monkeypatch.setattr(
        stage_history_etl,
        "truncate_and_insert",
        lambda table, rows: captured.update(table=table, rows=rows) or len(rows),
    )
    monkeypatch.setattr(
        stage_history_etl,
        "bulk_upsert",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("full refresh must not use incremental upsert")
        ),
    )

    assert stage_history_etl.run_etl(full_refresh=True) == 1
    assert captured["table"] == "deal_stage_history"
    assert captured["rows"][0]["entered_at"] == datetime(2026, 1, 2)


def test_weekly_builders_reconcile_and_keep_zero_weeks(tmp_path, monkeypatch):
    db_path = tmp_path / "weekly.duckdb"
    _seed_weekly_db(db_path)
    monkeypatch.setattr(core.db, "DUCKDB_FILE", str(db_path))

    geography.run_etl()
    progression.build_weekly_management()
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        first = con.execute(
            "SELECT week_start, report_start FROM rpt_weekly_calendar ORDER BY week_start LIMIT 1"
        ).fetchone()
        assert first == (datetime(2025, 12, 29).date(), datetime(2026, 1, 1).date())
        assert con.execute("SELECT COUNT(*) FROM rpt_weekly_calendar").fetchone()[0] == 30

        # INITIAL is excluded and historical value is preserved.
        assert con.execute("SELECT COUNT(*) FROM rpt_weekly_stage_changes").fetchone()[0] == 1
        assert con.execute(
            "SELECT amount_at_change_usd FROM rpt_weekly_stage_changes"
        ).fetchone()[0] == 100
        movement = con.execute("""
            SELECT stage_path_in_week, stage_path_2026_through_today,
                   current_amount_usd, last_amount_at_change_usd,
                   historical_value_status, current_value_rank_in_week
            FROM rpt_weekly_deal_movement_summary
        """).fetchone()
        assert movement == (
            "New → Qualified", "New → Qualified", 150, 100,
            "Historical amount available", 1,
        )

        # Future activity is excluded; unlinked activity remains visible.
        totals = con.execute("""
            SELECT SUM(activities_logged), SUM(meetings_booked),
                   SUM(meetings_scheduled), SUM(meetings_completed)
            FROM rpt_weekly_deal_activity
        """).fetchone()
        assert totals == (6, 4, 2, 1)
        assert con.execute("""
            SELECT SUM(activities_logged) FROM rpt_weekly_deal_activity
            WHERE association_status = 'Unlinked'
        """).fetchone()[0] == 1

        summary_totals = con.execute("""
            SELECT SUM(activities_logged), SUM(meetings_booked),
                   SUM(meetings_scheduled), SUM(meetings_completed)
            FROM rpt_weekly_management_summary
        """).fetchone()
        assert summary_totals == totals

        country_totals = con.execute("""
            SELECT SUM(stage_changes), SUM(activities_logged),
                   SUM(meetings_booked), SUM(meetings_scheduled),
                   SUM(meetings_completed)
            FROM rpt_weekly_country_summary
        """).fetchone()
        pipeline_totals = con.execute("""
            SELECT SUM(stage_changes), SUM(activities_logged),
                   SUM(meetings_booked), SUM(meetings_scheduled),
                   SUM(meetings_completed)
            FROM rpt_weekly_management_summary
        """).fetchone()
        assert country_totals == pipeline_totals
        assert con.execute("""
            SELECT COUNT(*) FROM rpt_weekly_country_summary
            WHERE week_start = DATE '2026-02-02' AND pipeline = 'P1'
              AND country = 'Singapore' AND stage_changes = 0
              AND activities_logged = 0
        """).fetchone()[0] == 1

        quality = con.execute("""
            SELECT created_at_coverage_pct, future_event_records
            FROM rpt_activity_data_quality
        """).fetchone()
        assert quality == (100.0, 1)

        # A later zero week still exists for every pipeline in the summary.
        assert con.execute("""
            SELECT COUNT(*) FROM rpt_weekly_management_summary
            WHERE week_start = DATE '2026-02-02' AND pipeline = 'P1'
              AND stage_changes = 0 AND activities_logged = 0
        """).fetchone()[0] == 1
    finally:
        con.close()


def test_weekly_leaderboard_snapshot_and_slippage(tmp_path, monkeypatch):
    from datetime import date

    db_path = tmp_path / "weekly-leaderboard.duckdb"
    _seed_weekly_db(db_path)
    monkeypatch.setattr(core.db, "DUCKDB_FILE", str(db_path))

    geography.run_etl()
    progression.build_weekly_management()

    # --- Leaderboard math (all reads via execute_sql: writable single-process,
    # no read_only lock to juggle). d1 was created + moved FORWARD in ISO week
    # 2025-12-29 by owner o1; never won/closed, so win_rate is low-volume 0 and
    # the lone rep ranks #1.
    lb = core.db.execute_sql(
        """
        SELECT week_start, deal_owner, bookings_won_usd, deals_won,
               pipeline_created_usd, deals_created, forward_moves, backward_moves,
               net_progressions, deals_closed, deals_lost, win_rate, low_volume,
               rank_in_week
        FROM rpt_weekly_rep_leaderboard
        """,
        fetch=True,
    )
    assert lb == [
        (date(2025, 12, 29), "o1", 0.0, 0, 150.0, 1, 1, 0, 1, 0, 0, 0.0, True, 1)
    ]

    # --- Snapshot: one current-week row for the open deal, weighted = amount×prob.
    snap = core.db.execute_sql(
        """
        SELECT deal_id, close_date, ROUND(weighted_amount, 2), probability
        FROM fact_deal_weekly_snapshot
        """,
        fetch=True,
    )
    assert snap == [("d1", date(2026, 8, 31), 75.0, 50.0)]

    # Idempotent per week_start: re-running keeps a single current-week row.
    progression.build_deal_weekly_snapshot()
    assert core.db.execute_sql(
        "SELECT COUNT(*) FROM fact_deal_weekly_snapshot", fetch=True
    ) == [(1,)]

    # --- Slippage needs >= 2 weekly snapshots; empty with only the current week.
    assert core.db.execute_sql(
        "SELECT COUNT(*) FROM rpt_weekly_slippage", fetch=True
    ) == [(0,)]

    # Seed a synthetic prior-week snapshot (close_date one quarter earlier). The
    # current close_date (2026-08-31) is later, so d1 slips 62 days out of quarter.
    core.db.execute_sql(
        """
        INSERT INTO fact_deal_weekly_snapshot (
            week_start, deal_id, snapshot_at, deal_owner, pipeline,
            dealstage_name, stage_id, close_date, amount_usd, probability,
            weighted_amount, country
        ) VALUES (
            DATE '2026-06-29', 'd1', NOW(), 'o1', 'P1', 'Qualified',
            'st-qualified', DATE '2026-06-30', 150, 50, 75, 'Singapore'
        )
        """
    )
    progression.build_weekly_slippage()
    slip = core.db.execute_sql(
        """
        SELECT deal_id, dealname, pipeline, deal_owner, prev_close_date,
               close_date, days_slipped, out_of_quarter
        FROM rpt_weekly_slippage
        """,
        fetch=True,
    )
    assert slip == [
        ("d1", "Deal one", "P1", "o1",
         date(2026, 6, 30), date(2026, 8, 31), 62, True)
    ]
