# 2026 Weekly Management Report

The Weekly Deal Review page contains three views: a zero-filled 2026 overview,
selected-week stage movement, and weekly activity plus explicitly current-state
deal readiness. Weeks are ISO Monday–Sunday; the first reporting week starts
2025-12-29 but counts events from 2026-01-01, and the current week stops at now.

## Historical facts

- `rpt_weekly_calendar`: every reporting week, including zero weeks.
- `rpt_weekly_stage_changes`: one non-INITIAL stage transition per row. Historical
  USD value comes from HubSpot amount history and stays null when unavailable;
  current value is separate. `Reason not captured` is never replaced by an
  inference. The latest linked activity in the preceding seven days is context.
- `rpt_weekly_deal_activity`: one deal/week row plus an explicit Unlinked row.
  Activity creation time defines logged/booked week. Meeting start defines the
  scheduled week; completed requires outcome `COMPLETED`. Deal attribution is
  classified Direct / Inferred / Ambiguous / Unlinked and ambiguous activities
  are never assigned to an arbitrary deal.
- `rpt_weekly_management_summary`: zero-filled week × pipeline totals and linkage
  coverage.
- `rpt_weekly_country_summary`: the same event totals at zero-filled week ×
  pipeline × current-country grain. Summing country rows reconciles to the
  existing pipeline summary.
- `rpt_weekly_deal_movement_summary`: one moved deal per week, with the ordered
  weekly path, 2026-through-today path, current USD amount, and separately
  labelled last historical amount-at-change. The notebook filters first, then
  ranks the selected deals by current USD value.

The broader activity marts distinguish CRM logging from genuine engagement:
completed calls, sent/incoming emails, and completed meetings are documented
customer touches; notes, tasks, failed calls, and merely scheduled meetings remain
execution signals but do not refresh engagement health. Historical stage analysis
matches the event timestamp to `deal_stage_history` instead of using current stage.

`dim_deal_geography` is the single current-country mapping. It prefers the direct
deal-company association and permits an activity-company fallback only when that
company is unique; ambiguous candidates remain Unknown. It preserves the raw
country, normalizes controlled aliases (`Viet Nam`/`Vietnam`, US variants, and UK
variants), and publishes a missing-data status. Current company country is used
as geography and labelled current, not historical.
Weeks with at least 25 movements and at least three times the median active-week
volume are flagged as possible bulk CRM changes.

## Current readiness

`rpt_deal_weekly_review` remains a current open/stalled-deal action list. It shows
current stage, amount, HubSpot probability, close date, engagement, movement,
activity, and six-field CRM completeness. It is never back-projected into a
historical week and is not presented as a close-probability model.

## Required one-time refresh

Run a full activity refresh to populate `activity_created_at`, a full stage-history
refresh to populate `amount_at_change`, then rebuild progression reporting. Until
then the page correctly shows missing historical value and booking/logging metrics.

## Future CRM fields

For authoritative causality, create controlled `stage_change_reason`, optional
`stage_change_reason_note`, `next_step`, and `next_step_date` HubSpot properties and
capture their history. The prototype does not create or infer them.
