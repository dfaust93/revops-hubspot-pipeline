"""
Shared test fixtures: an in-memory DuckDB seeded with synthetic CRM data
covering the edge cases the DQ checks target. Tests never touch the live DB.
"""

from datetime import datetime, timedelta

import duckdb
import pytest

NOW = datetime.now()


def days_ago(n: int) -> datetime:
    return NOW - timedelta(days=n)


RAW_SCHEMA = """
CREATE TABLE deals (
    id VARCHAR PRIMARY KEY, dealname VARCHAR, amount DOUBLE,
    dealstage VARCHAR, dealstage_name VARCHAR, pipeline VARCHAR,
    closedate TIMESTAMP, createdate TIMESTAMP, hs_lastmodifieddate TIMESTAMP,
    hs_object_id VARCHAR, deal_owner VARCHAR, deal_currency VARCHAR,
    hs_forecast_amount DOUBLE, probability DOUBLE,
    hs_analytics_source VARCHAR, hs_first_touch_converting_campaign VARCHAR,
    hs_last_touch_converting_campaign VARCHAR,
    is_won BOOLEAN, is_closed BOOLEAN, is_loss BOOLEAN,
    updated_at TIMESTAMP, company_id VARCHAR
);
CREATE TABLE companies (
    id VARCHAR PRIMARY KEY, name VARCHAR, domain VARCHAR, industry VARCHAR,
    annualrevenue DOUBLE, numberofemployees INTEGER, city VARCHAR,
    state VARCHAR, country VARCHAR, phone VARCHAR, hs_lead_status VARCHAR,
    hubspot_owner_id VARCHAR, createdate TIMESTAMP,
    lastmodifieddate TIMESTAMP, updated_at TIMESTAMP
);
CREATE TABLE contacts (
    id VARCHAR PRIMARY KEY, email VARCHAR, firstname VARCHAR, lastname VARCHAR,
    full_name VARCHAR, phone VARCHAR, company VARCHAR, company_id VARCHAR,
    jobtitle VARCHAR, hs_lead_status VARCHAR, hs_lead_score VARCHAR,
    lifecyclestage VARCHAR, hubspot_owner_id VARCHAR,
    createdate TIMESTAMP, lastmodifieddate TIMESTAMP, updated_at TIMESTAMP
);
CREATE TABLE activities (
    id VARCHAR PRIMARY KEY, activity_type VARCHAR, activity_created_at TIMESTAMP,
    hs_timestamp TIMESTAMP,
    subject VARCHAR, body VARCHAR, direction VARCHAR, status VARCHAR,
    outcome VARCHAR, location VARCHAR, meeting_start TIMESTAMP,
    meeting_end TIMESTAMP, call_to_number VARCHAR, task_priority VARCHAR,
    task_type VARCHAR, task_due_date TIMESTAMP, hubspot_owner_id VARCHAR,
    deal_id VARCHAR, contact_id VARCHAR, company_id VARCHAR
);
CREATE TABLE deal_stage_history (
    id BIGINT, deal_id VARCHAR NOT NULL, dealname VARCHAR,
    pipeline VARCHAR NOT NULL, from_stage_id VARCHAR, from_stage_name VARCHAR,
    to_stage_id VARCHAR NOT NULL, to_stage_name VARCHAR NOT NULL,
    stage_order_from SMALLINT, stage_order_to SMALLINT NOT NULL,
    entered_at TIMESTAMP NOT NULL, exited_at TIMESTAMP, days_in_stage DOUBLE,
    direction VARCHAR NOT NULL, source_type VARCHAR, amount_at_change DOUBLE,
    amount_at_change_usd DOUBLE, created_at TIMESTAMP
);
CREATE TABLE dim_stage (
    stage_id VARCHAR PRIMARY KEY, pipeline VARCHAR, stage_name VARCHAR,
    canonical_order SMALLINT, class VARCHAR,
    is_open BOOLEAN, is_won BOOLEAN, is_lost BOOLEAN,
    is_stalled BOOLEAN, is_terminal BOOLEAN, is_legacy BOOLEAN
);
"""

# Stage taxonomy (single source of truth, joined on stage_id alone). Matches the
# stage_ids used by SEED_DEALS / SEED_HISTORY.
# (stage_id, stage_name, canonical_order, is_open, is_won, is_lost)
SEED_STAGES = [
    ("st-meeting", "Meeting Setup", 1, True, False, False),
    ("st-demo", "Demo Presented", 2, True, False, False),
    ("st-proposal", "Proposal Stage", 5, True, False, False),
    ("st-nda", "NDA", 4, True, False, False),
    ("st-won", "Closed Won", 7, False, True, False),
    ("st-lost", "Closed Lost", 8, False, False, True),
]

# Column order matches the deals DDL above.
DEAL_DEFAULTS = dict(
    amount=10000.0,
    dealstage="st-demo",
    dealstage_name="Demo Presented",
    pipeline="Vantage PH",
    closedate=days_ago(-30),  # 30 days in the future
    createdate=days_ago(60),
    hs_lastmodifieddate=days_ago(2),
    deal_owner="owner-1",
    deal_currency="USD",
    probability=50.0,
    is_won=False,
    is_closed=False,
    is_loss=False,
    company_id="c1",
)


def make_deal(deal_id: str, name: str, **overrides) -> dict:
    row = dict(DEAL_DEFAULTS)
    row.update(overrides)
    row["id"] = deal_id
    row["dealname"] = name
    row["hs_object_id"] = deal_id
    return row


SEED_DEALS = [
    make_deal("d01", "Healthy open deal"),
    make_deal("d02", "Missing amount", amount=None),
    make_deal("d03", "Zero amount", amount=0.0),
    make_deal("d04", "Past close date", closedate=days_ago(10)),
    make_deal("d05", "Missing close date", closedate=None),
    make_deal("d06", "No owner", deal_owner=None),
    make_deal("d07", "No company", company_id=None),
    make_deal("d08", "Missing probability", probability=None),
    make_deal("d09", "Legacy stage", dealstage_name="Meeting Setup (legacy)",
              pipeline="Vantage PMF"),
    make_deal("d10", "Missing currency", deal_currency=None),
    make_deal("d11", "Mixed currency A", pipeline="pulse TH", deal_currency="THB"),
    make_deal("d12", "Mixed currency B", pipeline="pulse TH", deal_currency="USD"),
    make_deal("d13", "Won no closedate", dealstage="st-won",
              dealstage_name="Closed Won",
              closedate=None, is_won=True, is_closed=True),
    make_deal("d14", "Won flag mismatch", dealstage="st-won",
              dealstage_name="Closed Won", is_won=False, is_closed=True),
    make_deal("d15", "No stage history"),
    make_deal("d16", "History stage mismatch", dealstage="st-proposal",
              dealstage_name="Proposal Stage"),
    make_deal("d17", "Overlapping history"),
    make_deal("d18", "Negative dwell", dealstage="st-meeting",
              dealstage_name="Meeting Setup"),
    make_deal("d19", "Stale unmodified", hs_lastmodifieddate=days_ago(120)),
    make_deal("d20", "Healthy won deal", dealstage="st-won",
              dealstage_name="Closed Won",
              closedate=days_ago(5), is_won=True, is_closed=True),
    make_deal("d21", "Healthy lost deal", dealstage="st-lost",
              dealstage_name="Closed Lost",
              closedate=days_ago(5), is_loss=True, is_closed=True),
]

SEED_COMPANIES = [
    # (id, name, domain) — c2/c3 duplicate domain; c4/c5 duplicate normalized name
    ("c1", "Acme Corp", "acme.com"),
    ("c2", "Globex", "globex.com"),
    ("c3", "Globex Asia", "globex.com"),
    ("c4", "Initech Pte. Ltd.", "initech.sg"),
    ("c5", "Initech", "initech.io"),
]

# (deal_id, to_stage_id, to_stage_name, stage_order_to, entered_at, exited_at, days, direction)
SEED_HISTORY = [
    # d01: clean forward path, currently in Demo Presented
    ("d01", "st-meeting", "Meeting Setup", 1, days_ago(60), days_ago(40), 20.0, "INITIAL"),
    ("d01", "st-demo", "Demo Presented", 2, days_ago(40), None, None, "FORWARD"),
    # d16: latest history row says NDA but deals row says Proposal Stage
    ("d16", "st-nda", "NDA", 4, days_ago(30), None, None, "FORWARD"),
    # d17: overlapping intervals (exited after next entered)
    ("d17", "st-meeting", "Meeting Setup", 1, days_ago(50), days_ago(20), 30.0, "INITIAL"),
    ("d17", "st-demo", "Demo Presented", 2, days_ago(25), None, None, "FORWARD"),
    # d18: negative dwell
    ("d18", "st-meeting", "Meeting Setup", 1, days_ago(10), days_ago(15), -5.0, "INITIAL"),
    # d20: closed-won path
    ("d20", "st-meeting", "Meeting Setup", 1, days_ago(60), days_ago(5), 55.0, "INITIAL"),
    ("d20", "st-won", "Closed Won", 7, days_ago(5), None, None, "TERMINAL"),
]


@pytest.fixture()
def db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    for stmt in RAW_SCHEMA.strip().split(";"):
        if stmt.strip():
            con.execute(stmt)

    deal_cols = list(SEED_DEALS[0].keys())
    con.executemany(
        f"INSERT INTO deals ({', '.join(deal_cols)}) VALUES ({', '.join('?' * len(deal_cols))})",
        [[d[c] for c in deal_cols] for d in SEED_DEALS],
    )
    con.executemany(
        "INSERT INTO companies (id, name, domain) VALUES (?, ?, ?)",
        SEED_COMPANIES,
    )
    con.executemany(
        """INSERT INTO dim_stage
           (stage_id, stage_name, canonical_order, is_open, is_won, is_lost,
            class, is_stalled, is_terminal, is_legacy, pipeline)
           VALUES (?, ?, ?, ?, ?, ?, 'x', FALSE, FALSE, FALSE, 'Vantage PH')""",
        SEED_STAGES,
    )
    con.executemany(
        """INSERT INTO deal_stage_history
           (deal_id, pipeline, to_stage_id, to_stage_name, stage_order_to,
            entered_at, exited_at, days_in_stage, direction)
           VALUES (?, 'Vantage PH', ?, ?, ?, ?, ?, ?, ?)""",
        list(SEED_HISTORY),
    )
    # Recent activity on the healthy deal so engagement checks have data
    con.execute(
        "INSERT INTO activities (id, activity_type, hs_timestamp, deal_id, contact_id, company_id) "
        "VALUES ('a1', 'meetings', ?, 'd01', 'ct1', 'c1')",
        [days_ago(1)],
    )
    yield con
    con.close()
