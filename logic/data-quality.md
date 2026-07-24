# Data Quality — checks in business terms

Each night the pipeline runs a set of data-quality (DQ) checks against the deal
data. Some are **gating** — if they fail, the run can be stopped so bad numbers
never reach the dashboard. Others are advisory. Results feed the Data Quality
page (`dq_deal_flags`) and a scorecard. Source: `src/revops/quality/checks.py`.

## What each check looks for

| Check | Business meaning |
|-------|------------------|
| **deal_missing_amount** | Deal has no value (or ≤ 0) — can't be forecast or valued. |
| **deal_missing_probability** | No win-probability entered — forecast falls back to the 50% default. |
| **deal_close_date_missing** | No expected close date — can't be time-phased into a forecast. |
| **deal_close_date_past** | Close date is in the past but the deal isn't closed — stale forecast. |
| **deal_unassigned_owner** | No rep owns the deal — falls out of leaderboard accountability. |
| **deal_no_company** | Deal isn't linked to a company — breaks account-level reporting (the ~15% link gap). |
| **deal_currency_missing** | Deal has a value but no currency — money may be mis-aggregated. |
| **deal_in_legacy_stage** | Deal sits in a retired/renamed stage — should be migrated. |
| **deal_currency_mixed_pipeline** | A pipeline mixes currencies — sums across it are apples-and-oranges. |
| **deal_won_flag_mismatch** | The deal's stored won-flag disagrees with the stage name. *Intentional "drift canary"* — it is expected to fire and warns us if the raw HubSpot won-flag ever diverges from the taxonomy. |
| **history_missing** | No stage-change history for the deal — aging/velocity fall back to proxies. |
| **history_current_stage_mismatch** | The deal's current stage disagrees with its latest history row — sync problem. |
| **history_negative_dwell** | A stage stint computes as negative days — bad timestamps. |

## "Metric-grade" data
A deal is **metric-grade** when it passes the checks that matter for trustworthy
metrics (amount, probability, close date, owner, stage-history consistency). The
Overview page shows the share of deals that are metric-grade — a headline trust
indicator for the whole dashboard.

## Gating status (where it stands)
- **Gating (run stops on failure):** legacy-stage, mixed-currency-pipeline,
  history current-stage mismatch, history negative-dwell.
- **Advisory for now (pending CRM clean-up):** missing amount, past close date,
  and the won-flag drift canary — these reflect real data gaps in HubSpot that
  must be fixed at source before they can safely gate the run.

## How to read the scorecard
A check is reported with a **severity** (error / warning / info), the **number of
deals** failing, and a few example deal IDs. The goal over time is to drive the
error-severity checks to zero failures at source (in HubSpot), then promote them
to gating so the dashboard can never publish on bad data.
