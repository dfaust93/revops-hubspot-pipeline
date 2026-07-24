"""
Data quality check implementations + runner.

Each check id from definitions/quality_checks.yml maps to a function here that
returns (population_count, failing_ids). The runner computes fail percentages,
persists results to dq_check_results (append-only) and dq_deal_flags (replaced
each run), and returns the results for the scorecard.

Stage classification here intentionally matches v1 (`ILIKE '%won%'`) until
dim_stage exists in Phase 2 — the DQ module must measure the system as it is.
"""

import uuid
from datetime import datetime

from revops.config import QualityCheck, OPEN_PATTERN, CLOSED_PATTERN

OPEN = OPEN_PATTERN
CLOSED = CLOSED_PATTERN

SCOPE_COND = {"open": OPEN, "closed": CLOSED, "all": "TRUE"}


def _scalar(con, sql, params=None):
    return con.execute(sql, params or []).fetchone()[0]


def _ids(con, sql, params=None):
    return [str(r[0]) for r in con.execute(sql, params or []).fetchall()]


def _deal_population(con, scope):
    return _scalar(con, f"SELECT COUNT(*) FROM deals WHERE {SCOPE_COND[scope]}")


CHECKS = {}
CHECK_CONDITIONS = {}


def register(check_id):
    def deco(fn):
        CHECKS[check_id] = fn
        return fn

    return deco


def _simple_deal_check(check_id, condition):
    """Register a deal check that flags rows matching `condition` within scope."""

    @register(check_id)
    def _check(con, check: QualityCheck):
        scope = SCOPE_COND[check.scope]
        total = _deal_population(con, check.scope)
        failing = _ids(con, f"SELECT id FROM deals WHERE {scope} AND ({condition})")
        return total, failing

    CHECK_CONDITIONS[check_id] = condition


# TRY_CAST throughout: the live deals table stores timestamps/numerics as
# VARCHAR (it predates the typed DDL), and TRY_CAST treats unparseable or
# empty strings as missing — which is the honest interpretation.
_simple_deal_check("deal_missing_amount", "amount IS NULL OR amount <= 0")
_simple_deal_check(
    "deal_close_date_past",
    "TRY_CAST(closedate AS DATE) < CURRENT_DATE",
)
_simple_deal_check("deal_close_date_missing", "TRY_CAST(closedate AS DATE) IS NULL")
_simple_deal_check("deal_unassigned_owner", "deal_owner IS NULL OR TRIM(deal_owner) = ''")
_simple_deal_check("deal_no_company", "company_id IS NULL")
_simple_deal_check("deal_missing_probability", "TRY_CAST(probability AS DOUBLE) IS NULL")
_simple_deal_check("deal_in_legacy_stage", "dealstage_name LIKE '%(legacy)%'")
_simple_deal_check("deal_currency_missing", "amount > 0 AND (deal_currency IS NULL OR TRIM(deal_currency) = '')")
_simple_deal_check("deal_terminal_no_closedate", "TRY_CAST(closedate AS DATE) IS NULL")

# Complex deal-level failing conditions (used for is_metric_grade)
CHECK_CONDITIONS["deal_won_flag_mismatch"] = "COALESCE(TRY_CAST(is_won AS BOOLEAN), FALSE) != (dealstage_name ILIKE '%won%')"
CHECK_CONDITIONS["history_missing"] = "lh.deal_id IS NULL"
CHECK_CONDITIONS["history_current_stage_mismatch"] = "lh.hist_stage_id != d.dealstage"
CHECK_CONDITIONS["history_negative_dwell"] = "lh.min_dwell < 0"


@register("deal_won_flag_mismatch")
def _won_flag_mismatch(con, check):
    # dim_stage (joined on stage_id, the globally-unique PK) is the single source
    # of truth for won/lost/open. Flag any deal whose persisted is_won boolean
    # disagrees with it. Falls back to NULL=open via COALESCE.
    total = _deal_population(con, check.scope)
    failing = _ids(
        con,
        """SELECT d.id FROM deals d
           LEFT JOIN dim_stage s ON d.dealstage = s.stage_id
           WHERE COALESCE(TRY_CAST(d.is_won AS BOOLEAN), FALSE)
                 != COALESCE(s.is_won, FALSE)""",
    )
    return total, failing


@register("deal_currency_mixed_pipeline")
def _mixed_currency(con, check):
    total = _scalar(con, f"SELECT COUNT(DISTINCT pipeline) FROM deals WHERE {OPEN}")
    failing = _ids(
        con,
        f"""SELECT pipeline FROM deals
            WHERE {OPEN} AND deal_currency IS NOT NULL
            GROUP BY pipeline
            HAVING COUNT(DISTINCT deal_currency) > 1""",
    )
    return total, failing


@register("history_missing")
def _history_missing(con, check):
    total = _deal_population(con, check.scope)
    failing = _ids(
        con,
        f"""SELECT d.id FROM deals d
            LEFT JOIN deal_stage_history h ON h.deal_id = d.id
            WHERE {SCOPE_COND[check.scope].replace('dealstage_name', 'd.dealstage_name')}
              AND h.deal_id IS NULL""",
    )
    return total, failing


@register("history_current_stage_mismatch")
def _history_mismatch(con, check):
    total = _deal_population(con, check.scope)
    # compare by stage id, not name — stage labels get renamed in HubSpot
    # while history rows keep the label that was current at transition time
    failing = _ids(
        con,
        f"""WITH latest AS (
                SELECT deal_id, arg_max(to_stage_id, entered_at) AS hist_stage_id
                FROM deal_stage_history GROUP BY deal_id
            )
            SELECT d.id FROM deals d
            JOIN latest l ON l.deal_id = d.id
            WHERE {SCOPE_COND[check.scope].replace('dealstage_name', 'd.dealstage_name')}
              AND l.hist_stage_id != d.dealstage""",
    )
    return total, failing


@register("history_overlapping_intervals")
def _history_overlap(con, check):
    total = _deal_population(con, check.scope)
    failing = _ids(
        con,
        """SELECT DISTINCT deal_id FROM (
               SELECT deal_id, exited_at,
                      LEAD(entered_at) OVER (PARTITION BY deal_id ORDER BY entered_at)
                          AS next_entered
               FROM deal_stage_history
           ) WHERE exited_at IS NOT NULL AND next_entered IS NOT NULL
             AND exited_at > next_entered""",
    )
    return total, failing


@register("history_negative_dwell")
def _history_negative(con, check):
    total = _deal_population(con, check.scope)
    failing = _ids(
        con,
        "SELECT DISTINCT deal_id FROM deal_stage_history WHERE days_in_stage < 0",
    )
    return total, failing


@register("company_duplicate_domain")
def _dup_domain(con, check):
    total = _scalar(con, "SELECT COUNT(*) FROM companies")
    failing = _ids(
        con,
        """SELECT id FROM companies
           WHERE domain IS NOT NULL AND TRIM(domain) != ''
             AND domain IN (
                 SELECT domain FROM companies
                 WHERE domain IS NOT NULL AND TRIM(domain) != ''
                 GROUP BY domain HAVING COUNT(*) > 1
             )""",
    )
    return total, failing


@register("company_duplicate_name")
def _dup_name(con, check):
    total = _scalar(con, "SELECT COUNT(*) FROM companies")
    # normalize: lowercase, strip common legal suffixes and punctuation
    norm = """TRIM(REGEXP_REPLACE(REGEXP_REPLACE(LOWER(name),
              '\\b(pte|ltd|inc|llc|corp|co|gmbh|sdn|bhd)\\b\\.?', '', 'g'),
              '[.,]', '', 'g'))"""
    failing = _ids(
        con,
        f"""SELECT id FROM companies
            WHERE name IS NOT NULL AND {norm} IN (
                SELECT {norm} FROM companies WHERE name IS NOT NULL
                GROUP BY 1 HAVING COUNT(*) > 1
            )""",
    )
    return total, failing


@register("deal_stale_unmodified")
def _stale_unmodified(con, check):
    days = int(check.params.get("unmodified_days", 90))
    total = _deal_population(con, check.scope)
    failing = _ids(
        con,
        f"""SELECT id FROM deals WHERE {OPEN}
            AND TRY_CAST(hs_lastmodifieddate AS TIMESTAMP)
                < NOW() - INTERVAL {days} DAY""",
    )
    return total, failing


# ── Runner ────────────────────────────────────────────────────────────────────

RESULTS_DDL = """
CREATE TABLE IF NOT EXISTS dq_check_results (
    run_id        VARCHAR,
    run_at        TIMESTAMP,
    check_id      VARCHAR,
    entity        VARCHAR,
    severity      VARCHAR,
    scope         VARCHAR,
    total_count   INTEGER,
    failing_count INTEGER,
    fail_pct      DOUBLE,
    threshold_pct DOUBLE,
    status        VARCHAR,
    gate          BOOLEAN,
    sample_ids    VARCHAR[]
)
"""


def run_checks(con, checks: list[QualityCheck]) -> list[dict]:
    """Run all enabled checks, persist results, return them."""
    con.execute(RESULTS_DDL)
    run_id = uuid.uuid4().hex[:12]
    run_at = datetime.now()
    results = []

    for check in checks:
        if not check.enabled:
            continue
        impl = CHECKS.get(check.id)
        if impl is None:
            # Mark as broken instead of crashing
            results.append({
                "run_id": run_id,
                "run_at": run_at,
                "check_id": check.id,
                "entity": check.entity,
                "severity": check.severity,
                "scope": check.scope,
                "total_count": 0,
                "failing_count": 0,
                "fail_pct": 0.0,
                "threshold_pct": check.max_fail_pct,
                "status": "broken",
                "gate": check.gate,
                "sample_ids": [],
            })
            continue

        try:
            total, failing = impl(con, check)
            fail_pct = round(100.0 * len(failing) / total, 2) if total else 0.0
            results.append(
                {
                    "run_id": run_id,
                    "run_at": run_at,
                    "check_id": check.id,
                    "entity": check.entity,
                    "severity": check.severity,
                    "scope": check.scope,
                    "total_count": total,
                    "failing_count": len(failing),
                    "fail_pct": fail_pct,
                    "threshold_pct": check.max_fail_pct,
                    "status": "fail" if fail_pct > check.max_fail_pct else "pass",
                    "gate": check.gate,
                    "sample_ids": failing[:10],
                }
            )
        except Exception as e:
            # Log implementation failure and mark as broken
            print(f"  [ERROR] Check '{check.id}' failed to execute: {e}")
            results.append({
                "run_id": run_id,
                "run_at": run_at,
                "check_id": check.id,
                "entity": check.entity,
                "severity": check.severity,
                "scope": check.scope,
                "total_count": 0,
                "failing_count": 0,
                "fail_pct": 0.0,
                "threshold_pct": check.max_fail_pct,
                "status": "broken",
                "gate": check.gate,
                "sample_ids": [],
            })

    con.executemany(
        """INSERT INTO dq_check_results VALUES
           (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            tuple(r[k] for k in (
                "run_id", "run_at", "check_id", "entity", "severity", "scope",
                "total_count", "failing_count", "fail_pct", "threshold_pct",
                "status", "gate", "sample_ids",
            ))
            for r in results
        ],
    )
    return results


def build_deal_flags(con, checks: list[QualityCheck]):
    """Per-deal wide boolean flags — the join surface for metric coverage."""

    # Programmatically build the is_metric_grade clause
    # A deal is metric-grade if it passes all enabled error-severity checks
    error_conditions = []
    for c in checks:
        if c.enabled and c.entity == "deal" and c.severity == "error":
            cond = CHECK_CONDITIONS.get(c.id)
            if cond:
                # Qualify deal columns with 'd.'
                # We use a simple replace for dealstage_name as it's the most common
                qcond = cond.replace("dealstage_name", "d.dealstage_name")
                # A check only applies within its scope: an open-scoped check
                # (e.g. close_date_past) must not flag a won/lost deal that
                # legitimately matches the raw condition. COALESCE(...,FALSE)
                # so a deal with no history row (NULL condition) is not flagged
                # — it has nothing to fail. Fail only when in scope AND true.
                scope_cond = SCOPE_COND[c.scope].replace("dealstage_name", "d.dealstage_name")
                error_conditions.append(
                    f"NOT COALESCE(({scope_cond}) AND ({qcond}), FALSE)"
                )

    metric_grade_sql = " (" + " AND ".join(error_conditions) + ") " if error_conditions else "TRUE"

    con.execute(f"""
        CREATE OR REPLACE TABLE dq_deal_flags AS
        WITH latest_hist AS (
            SELECT deal_id,
                   arg_max(to_stage_id, entered_at) AS hist_stage_id,
                   COUNT(*) AS hist_rows,
                   MIN(days_in_stage) AS min_dwell
            FROM deal_stage_history GROUP BY deal_id
        )
        SELECT
            d.id AS deal_id,
            d.pipeline,
            ({OPEN.replace('dealstage_name', 'd.dealstage_name')}) AS is_open,
            (d.amount IS NOT NULL AND d.amount > 0)             AS has_amount,
            (TRY_CAST(d.closedate AS DATE) IS NOT NULL)         AS has_close_date,
            (TRY_CAST(d.closedate AS DATE) IS NULL
                OR TRY_CAST(d.closedate AS DATE) >= CURRENT_DATE
                OR {CLOSED.replace('dealstage_name', 'd.dealstage_name')})
                                                                AS close_date_valid,
            (d.deal_owner IS NOT NULL AND TRIM(d.deal_owner) != '') AS has_owner,
            (d.company_id IS NOT NULL)                          AS has_company,
            (TRY_CAST(d.probability AS DOUBLE) IS NOT NULL)     AS has_probability,
            (d.deal_currency IS NOT NULL)                       AS has_currency,
            (d.dealstage_name LIKE '%(legacy)%')                AS in_legacy_stage,
            (COALESCE(TRY_CAST(d.is_won AS BOOLEAN), FALSE)
                != (d.dealstage_name ILIKE '%won%'))            AS won_flag_mismatch,
            (lh.deal_id IS NOT NULL)                            AS has_history,
            (lh.deal_id IS NULL OR lh.hist_stage_id = d.dealstage)
                                                                AS history_consistent,
            COALESCE(lh.min_dwell >= 0, TRUE)                   AS dwell_valid,
            {metric_grade_sql} AS is_metric_grade
        FROM deals d
        LEFT JOIN latest_hist lh ON lh.deal_id = d.id
    """)
