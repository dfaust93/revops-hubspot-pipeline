"""
Render DQ results as a markdown scorecard + console summary.

Grade = weighted pass rate across checks (error×3, warn×1, info×0),
where a check contributes its pass fraction (1 - fail_pct/100).
"""

SEVERITY_WEIGHT = {"error": 3, "warn": 1, "info": 0}

GRADE_BANDS = [(97, "A"), (93, "A-"), (88, "B+"), (83, "B"), (78, "B-"),
               (70, "C"), (60, "D"), (0, "F")]


def overall_grade(results: list[dict]) -> tuple[float, str]:
    num, den = 0.0, 0.0
    for r in results:
        w = SEVERITY_WEIGHT[r["severity"]]
        if w == 0 or r["total_count"] == 0:
            continue
        num += w * (1 - r["fail_pct"] / 100.0)
        den += w
    score = round(100.0 * num / den, 1) if den else 100.0
    grade = next(g for floor, g in GRADE_BANDS if score >= floor)
    return score, grade


def _previous_fail_pcts(con) -> dict:
    """fail_pct per check from the run before the latest one."""
    rows = con.execute("""
        WITH runs AS (
            SELECT DISTINCT run_at FROM dq_check_results
            ORDER BY run_at DESC LIMIT 2 OFFSET 1
        )
        SELECT check_id, fail_pct FROM dq_check_results
        WHERE run_at IN (SELECT run_at FROM runs)
    """).fetchall()
    return dict(rows)


def _trend(prev: float | None, curr: float) -> str:
    if prev is None:
        return "·"
    if curr > prev:
        return "↑"  # worse
    if curr < prev:
        return "↓"  # better
    return "→"


def fix_first_deals(con, limit: int = 10) -> list[tuple]:
    """Deals failing the most error-level flags, biggest amounts first."""
    return con.execute(f"""
        SELECT f.deal_id, d.dealname, d.pipeline, d.deal_owner, d.amount,
            (CASE WHEN NOT f.has_amount THEN 1 ELSE 0 END
           + CASE WHEN NOT f.close_date_valid THEN 1 ELSE 0 END
           + CASE WHEN f.in_legacy_stage THEN 1 ELSE 0 END
           + CASE WHEN f.won_flag_mismatch THEN 1 ELSE 0 END
           + CASE WHEN NOT f.history_consistent THEN 1 ELSE 0 END
           + CASE WHEN NOT f.dwell_valid THEN 1 ELSE 0 END) AS error_flags
        FROM dq_deal_flags f
        JOIN deals d ON d.id = f.deal_id
        WHERE NOT f.is_metric_grade AND f.is_open
        ORDER BY error_flags DESC, d.amount DESC NULLS LAST
        LIMIT {int(limit)}
    """).fetchall()


def render_markdown(con, results: list[dict]) -> str:
    score, grade = overall_grade(results)
    prev = _previous_fail_pcts(con)
    run_at = results[0]["run_at"].strftime("%Y-%m-%d %H:%M") if results else "n/a"

    coverage = con.execute(
        "SELECT COUNT(*) FILTER (is_metric_grade), COUNT(*) FROM dq_deal_flags"
    ).fetchone()
    metric_grade_pct = round(100.0 * coverage[0] / coverage[1], 1) if coverage[1] else 0

    lines = [
        "# Data Quality Scorecard",
        "",
        f"**Run:** {run_at}  |  **Grade: {grade} ({score}/100)**  |  "
        f"**Metric-grade deals: {metric_grade_pct}%** "
        f"({coverage[0]}/{coverage[1]} pass all error-level checks)",
        "",
        "| Check | Sev | Failing | Fail % | Threshold | Status | Trend |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    for r in sorted(results, key=lambda r: ({"error": 0, "warn": 1, "info": 2}[r["severity"]], -r["fail_pct"])):
        status = "❌ FAIL" if r["status"] == "fail" else "✅ pass"
        lines.append(
            f"| {r['check_id']} | {r['severity']} | "
            f"{r['failing_count']}/{r['total_count']} | {r['fail_pct']}% | "
            f"{r['threshold_pct']}% | {status} | {_trend(prev.get(r['check_id']), r['fail_pct'])} |"
        )

    lines += ["", "## Fix-first deals (open, failing error-level checks)", ""]
    rows = fix_first_deals(con)
    if rows:
        lines += [
            "| Deal | Pipeline | Owner | Amount | Error flags |",
            "|---|---|---|---:|---:|",
        ]
        for deal_id, name, pipeline, owner, amount, n_flags in rows:
            amt = f"{amount:,.0f}" if amount else "—"
            lines.append(f"| {name} ({deal_id}) | {pipeline} | {owner or '—'} | {amt} | {n_flags} |")
    else:
        lines.append("None — every open deal is metric-grade. 🎉")

    lines.append("")
    return "\n".join(lines)


def render_console(results: list[dict]) -> str:
    score, grade = overall_grade(results)
    failed = [r for r in results if r["status"] == "fail"]
    lines = [f"  DQ grade: {grade} ({score}/100) — {len(failed)}/{len(results)} checks failing"]
    for r in sorted(failed, key=lambda r: -r["fail_pct"]):
        lines.append(
            f"    [{r['severity'].upper():5}] {r['check_id']}: "
            f"{r['failing_count']}/{r['total_count']} ({r['fail_pct']}% > {r['threshold_pct']}%)"
        )
    return "\n".join(lines)
