from datetime import date, datetime, timedelta, timezone

import core.db
from analytics import pipeline
from etl.activities import (
    _association_next_inputs,
    _association_rows,
    _drop_future_activities,
    _event_time,
    _transform,
    build_activity_deal_attribution,
)
from etl import geography


def test_activity_transform_keeps_source_metadata():
    row = _transform(
        {
            "id": "a1",
            "createdAt": "2026-01-02T03:04:05Z",
            "updatedAt": "2026-01-03T03:04:05Z",
            "archived": False,
            "properties": {"hs_timestamp": "2026-01-04T03:04:05Z"},
        },
        "calls",
    )

    assert row["activity_created_at"].year == 2026
    assert row["activity_updated_at"].day == 3
    assert row["archived"] is False
    assert row["ingested_at"] is not None


def _row(activity_type, *, hs_timestamp=None, meeting_start=None):
    return {
        "id": f"{activity_type}-1",
        "activity_type": activity_type,
        "hs_timestamp": hs_timestamp,
        "meeting_start": meeting_start,
    }


def test_event_time_prefers_meeting_start_for_meetings():
    ms = datetime(2026, 7, 25, 10, tzinfo=timezone.utc)
    ts = datetime(2026, 7, 20, 10, tzinfo=timezone.utc)
    assert _event_time(_row("meetings", hs_timestamp=ts, meeting_start=ms)) == ms
    # Non-meetings, or a meeting with no start time, fall back to hs_timestamp.
    assert _event_time(_row("meetings", hs_timestamp=ts, meeting_start=None)) == ts
    assert _event_time(_row("calls", hs_timestamp=ts, meeting_start=ms)) == ts


def test_drop_future_activities_by_event_date():
    today = date(2026, 7, 23)
    tomorrow = datetime(2026, 7, 24, 9, tzinfo=timezone.utc)
    later_today = datetime(2026, 7, 23, 23, tzinfo=timezone.utc)
    yesterday = datetime(2026, 7, 22, 9, tzinfo=timezone.utc)

    rows = [
        _row("meetings", meeting_start=tomorrow),        # future meeting → dropped
        _row("meetings", meeting_start=later_today),     # today → kept
        _row("meetings", hs_timestamp=tomorrow),         # no start, future ts → dropped
        _row("calls", hs_timestamp=tomorrow),            # future call → dropped
        _row("emails", hs_timestamp=yesterday),          # past → kept
        _row("notes", hs_timestamp=None),                # no event time → kept
    ]

    kept, dropped = _drop_future_activities(rows, today)
    assert dropped == 3
    assert [r["id"] for r in kept] == ["meetings-1", "emails-1", "notes-1"]


def test_drop_future_activities_defaults_to_utc_today():
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    kept, dropped = _drop_future_activities([_row("meetings", meeting_start=tomorrow)])
    assert dropped == 1 and kept == []


def test_association_parser_preserves_all_targets_labels_and_paging():
    payload = {
        "results": [
            {
                "from": {"id": "a1"},
                "to": [
                    {
                        "toObjectId": "d1",
                        "associationTypes": [
                            {"category": "HUBSPOT_DEFINED", "typeId": 1, "label": None},
                            {"category": "USER_DEFINED", "typeId": 99, "label": "Buying deal"},
                        ],
                    },
                    {"toObjectId": "d2"},
                ],
                "paging": {"next": {"after": "cursor-2"}},
            }
        ]
    }

    rows = _association_rows(payload, "meetings", "deals")
    assert {(r["object_id"], r["association_type_id"]) for r in rows} == {
        ("d1", 1), ("d1", 99), ("d2", -1)
    }
    assert _association_next_inputs(payload) == [{"id": "a1", "after": "cursor-2"}]


def test_conservative_deal_attribution(tmp_path, monkeypatch):
    db_path = tmp_path / "activity-model.duckdb"
    monkeypatch.setattr(core.db, "DUCKDB_FILE", str(db_path))

    with core.db.get_conn() as con:
        con.execute("INSERT INTO companies (id) VALUES ('c1'), ('c2'), ('c3')")
        con.execute("""
            INSERT INTO deals (id, dealname, pipeline, company_id) VALUES
            ('d1', 'Direct', 'P1', 'c1'),
            ('d2', 'Only company deal', 'P1', 'c2'),
            ('d3', 'Ambiguous one', 'P1', 'c3'),
            ('d4', 'Ambiguous two', 'P1', 'c3')
        """)
        con.execute("""
            INSERT INTO activities (id, activity_type, company_id, ingested_at) VALUES
            ('a1', 'calls', 'c1', ?),
            ('a2', 'notes', 'c2', ?),
            ('a3', 'tasks', 'c3', ?),
            ('a4', 'meetings', NULL, ?)
        """, [datetime.now()] * 4)
        con.execute("""
            INSERT INTO activity_associations (
                activity_type, activity_id, object_type, object_id, association_type_id
            ) VALUES ('calls', 'a1', 'deal', 'd1', -1)
        """)

    assert build_activity_deal_attribution() == 4
    with core.db.get_conn() as con:
        rows = con.execute("""
            SELECT activity_id, deal_id, attribution_method, candidate_deal_count
            FROM activity_deal_attribution ORDER BY activity_id
        """).fetchall()

    assert rows == [
        ("a1", "d1", "DIRECT", 1),
        ("a2", "d2", "COMPANY_SINGLE", 1),
        ("a3", None, "AMBIGUOUS_COMPANY", 2),
        ("a4", None, "UNLINKED", 0),
    ]


def test_decision_activity_marts_keep_zero_deals_and_true_touches(tmp_path, monkeypatch):
    db_path = tmp_path / "activity-marts.duckdb"
    monkeypatch.setattr(core.db, "DUCKDB_FILE", str(db_path))

    with core.db.get_conn() as con:
        con.execute("""
            CREATE TABLE dim_stage (
                stage_id VARCHAR PRIMARY KEY, pipeline VARCHAR, stage_name VARCHAR,
                canonical_order INTEGER, is_open BOOLEAN, is_won BOOLEAN,
                is_lost BOOLEAN, is_stalled BOOLEAN
            )
        """)
        con.execute("""
            INSERT INTO dim_stage VALUES
            ('open', 'P1', 'Open', 1, TRUE, FALSE, FALSE, FALSE),
            ('won', 'P1', 'Won', 2, FALSE, TRUE, FALSE, FALSE),
            ('lost', 'P1', 'Lost', 2, FALSE, FALSE, TRUE, FALSE)
        """)
        con.execute("""
            INSERT INTO deals (
                id, dealname, amount, dealstage, dealstage_name, pipeline,
                createdate, closedate, deal_owner, deal_currency
            ) VALUES
            ('dw', 'Won deal', 100, 'won', 'Won', 'P1', '2026-01-01', '2026-06-01', 'o1', 'USD'),
            ('dl', 'Lost deal', 80, 'lost', 'Lost', 'P1', '2026-01-01', '2026-06-01', 'o1', 'USD'),
            ('do', 'Open no activity', 50, 'open', 'Open', 'P1', '2026-01-01', NULL, 'o1', 'USD')
        """)
        con.execute("""
            INSERT INTO deal_stage_history (
                deal_id, pipeline, to_stage_id, to_stage_name, stage_order_to,
                entered_at, exited_at, direction
            ) VALUES
            ('dw', 'P1', 'open', 'Open', 1, '2026-01-01', '2026-06-01', 'INITIAL'),
            ('dl', 'P1', 'open', 'Open', 1, '2026-01-01', '2026-06-01', 'INITIAL')
        """)
        con.execute("""
            INSERT INTO activities (
                id, activity_type, activity_created_at, activity_updated_at,
                hs_timestamp, status, direction, archived, ingested_at
            ) VALUES
            ('a1', 'calls', '2026-05-01', '2026-05-01', '2026-05-01', 'COMPLETED', 'OUTBOUND', FALSE, NOW()),
            ('a2', 'emails', '2026-05-02', '2026-05-02', '2026-05-02', 'SENT', 'EMAIL', FALSE, NOW()),
            ('a3', 'notes', '2026-05-03', '2026-05-03', '2026-05-03', NULL, NULL, FALSE, NOW()),
            ('a4', 'calls', '2026-05-04', '2026-05-04', '2026-05-04', 'FAILED', 'OUTBOUND', FALSE, NOW())
        """)
        con.execute("""
            INSERT INTO activity_deal_attribution VALUES
            ('calls', 'a1', 'dw', 'DIRECT', 'HIGH', 1, NOW()),
            ('emails', 'a2', 'dl', 'COMPANY_SINGLE', 'MEDIUM', 1, NOW()),
            ('notes', 'a3', NULL, 'UNLINKED', 'NONE', 0, NOW()),
            ('calls', 'a4', 'dl', 'DIRECT', 'HIGH', 1, NOW())
        """)

    geography.run_etl()
    pipeline.build_deal_activity_metrics()
    pipeline.build_activity_by_stage()
    pipeline.build_win_loss_activities()
    pipeline.build_activity_summary()
    pipeline.build_engagement_correlation()

    with core.db.get_conn() as con:
        assert con.execute("SELECT COUNT(*) FROM rpt_deal_activity_metrics").fetchone()[0] == 3
        assert con.execute("""
            SELECT activity_records_logged, customer_touches
            FROM rpt_deal_activity_metrics WHERE deal_id = 'do'
        """).fetchone() == (0, 0)
        assert con.execute("""
            SELECT customer_touches, call_attempts, completed_calls
            FROM rpt_deal_activity_metrics WHERE deal_id = 'dl'
        """).fetchone() == (1, 1, 0)
        assert con.execute("SELECT SUM(records_created) FROM rpt_activity_summary").fetchone()[0] == 4
        assert con.execute("""
            SELECT SUM(activity_events), SUM(customer_touches)
            FROM rpt_activity_by_stage WHERE stage_match_status = 'Matched'
        """).fetchone() == (3, 2)
        assert con.execute("""
            SELECT closed_deals, won_deals, lost_deals, win_rate_closed_pct
            FROM rpt_engagement_correlation
            WHERE pipeline = 'All pipelines' AND customer_touch_band = '1-2'
        """).fetchone() == (2, 1, 1, 50.0)
