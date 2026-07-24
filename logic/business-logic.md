# Business Logic — every report explained

Grouped by where it appears on the dashboard. Each entry: **what business
question it answers → the rule in plain English → caveats**. Technical source in
parentheses. Read [foundations.md](foundations.md) first for the shared rules
(Won/Lost/Open/Stalled, win-rate definitions, forecast weighting).

---

## A. Pipeline health & win rate

### Pipeline health  (`rpt_pipeline_health`)
**Q: How healthy is each pipeline right now?**
- **Pipeline value** = total $ of **Open deals only** — money still in play.
  *(Previously this summed every deal ever created — won, lost and open — so the
  headline "pipeline" was really lifetime deal volume. The old figure is retained
  as "all-deals value" for reference.)*
- **Won value / Lost value** = $ of closed-won / closed-lost deals.
- **Win rate** = Won ÷ (Won + Lost) — the closed win rate (see foundations §3).
- Reported per pipeline. Source: `analytics/pipeline.py → build_pipeline_health`.

### Owner performance  (`rpt_owner_performance`)
**Q: How is each rep doing per pipeline?**
- Deal counts, won/lost counts, **win rate = Won ÷ total deals** (the "of all
  deals" definition — see foundations §3), total/won/lost value, average deal
  size. Per owner × pipeline. Source: `build_owner_performance`.

### Monthly KPI fact  (`rpt_deals_monthly`) — backs Overview, Forecast, Leaderboard
**Q: The above, but sliceable by any create-date range.**
- One row per **month a deal was created** × pipeline × owner, storing raw counts
  and sums (deals created, open/won/lost counts & values, raw + weighted
  forecast, days-to-close totals). The dashboard sums the selected months and
  derives ratios itself.
- Summing all months for a pipeline reproduces the all-time numbers above.
  Source: `build_deals_monthly`.

### Funnel by stage  (`rpt_funnel_monthly`)
**Q: How many open deals (and $) sit in each stage?**
- Deal count and value per created-month × pipeline × owner × stage. Stages
  ordered by the taxonomy's canonical order so differently-named pipelines line
  up on one funnel. Source: `build_funnel_monthly`.

---

## B. Deal aging  (`rpt_deal_stage_aging`) — Page 1

**Q: Which live deals are getting stuck, and for how long?**
- One row per **Open deal** (Stalled deals are deliberately **excluded** — they
  are a separate lifecycle state, reported under Deal Risk). Source:
  `analytics/progression.py → build_deal_stage_aging`.
- **Days in current stage** = today − the date the deal entered its present
  stage (foundations §5).
- **Aging buckets:** 0–7 / 8–14 / 15–30 / 31–60 / 60+ days.
- **Stale** = in stage > 30 days. **Slipped** = its close date is already in the
  past but the deal isn't closed.
- **Caveat:** a daily snapshot — the dashboard shows the latest day only. Large
  60+ counts are real and reflect deals never closed-out in HubSpot, not a
  calculation error.

---

## C. Forecast — Page 3

### Forecast summary  (`rpt_forecast_summary`)  & detail  (`rpt_forecast_detail`)
**Q: How much open revenue is realistically going to close?**
- **Forecast population** = Open **or** Stalled deals (everything not yet
  Won/Lost). Per pipeline × owner (summary) and per deal (detail).
- **Raw pipeline value** = unweighted $ of that population.
- **Probability-weighted value** = the weighting rule in foundations §4 (rep
  forecast if present, else amount × probability, else amount × 50%).
- **Rep forecast value** = sum of rep-entered forecast figures only.
- **Won YTD** = closed-won value with a close date this calendar year.
- Source: `build_forecast_summary` / `build_forecast_detail`.
- **Caveat:** the 50% default applies to deals where the rep never set a
  probability — a data-entry gap, not a real 50/50 odds.

---

## D. Velocity, conversion & deal risk — Pages 2 & 6

### Stage dwell time  (`rpt_stage_dwell_time`) — Page 2 "Time in stage (all deals)"
**Q: How long do deals typically sit in each stage?**
- Median / average / 90th-percentile days in each stage, across **all** deals
  that have passed through it (any outcome). Source:
  `analytics/lifecycle.py → build_stage_dwell_time`.

### Velocity benchmarks  (`mv_stage_velocity_benchmarks`) — Page 2 "won-deal pace"
**Q: How fast does a *healthy* deal move through each stage?**
- Same dwell statistics but computed from **Won deals only** — the "golden path"
  pace a live deal is measured against. Requires ≥3 won samples per stage.
  Source: `analytics/velocity.py → refresh_benchmarks`.
- **Caveat:** pipelines with fewer than ~1 won deal can't produce a benchmark, so
  their open deals fall back to a 14-day default pace.

### Stage-to-stage conversion  (`rpt_stage_conversion_rates`)
**Q: When a deal leaves a stage, where does it go and how often?**
- For each stage, the % of exits that went forward / backward / to a terminal
  stage. (Numerator = transitions to a given next stage; denominator = all exits
  from the from-stage.) Source: `build_stage_conversion_rates`.

### Deal Risk / velocity scoring  (`rpt_deal_velocity`) — Page 6
**Q: Which open deals need attention first, and why?**
Per open deal, each night:
- **Velocity ratio** = actual days in stage ÷ the won-deal benchmark for that
  stage. >1 means slower than healthy.
- **Velocity category** (priority order):
  - **Regressed** — last stage move was backward.
  - **Stalled** — >2× benchmark (3.5× for very large "whale" deals), or in a
    stalled-type stage, or no activity 15+ days.
  - **Slowing** — 1.2–2× benchmark, or no activity 8–14 days.
  - **Accelerating** — well under benchmark, moving forward, touched in last 7d.
  - **On track** — everything else.
- **Priority score (0–100, higher = act sooner)** blends: how far over expected
  stage time, how late-stage the deal is, the velocity category, and how recently
  it was touched, plus a penalty for any backward move. A deal that has already
  blown past the 90th-percentile benchmark is tagged a **"zombie"** and its score
  is **dampened ×0.4** (deprioritised — likely dead).
- **Intervention reason** — a human-readable line ("No activity for 21 days",
  "Close date has passed — update or re-forecast", etc.).
- Flags: **whale** (deal > 3× average open deal size), **zombie**, **slipped
  close date**. Source: `build_velocity_scores`.
- **Known caveat:** the score's documented "deal-value" component is not yet in
  the formula; deal size currently only drives the whale flag.

### Pipeline velocity  (`rpt_pipeline_velocity`)
**Q: How long do won deals take to close?**
- Average / median / min / max days from create to close, **Won deals only**, per
  pipeline. Source: `build_pipeline_velocity`.

---

## E. Lifecycle milestones  (`rpt_deal_stage_milestones`)

**Q: How long does each phase of the sales cycle take?**
- Per deal: date it hit key milestones (first demo = "SQL", NDA, POC, Proposal,
  Close), the time **in** POC, **days in SQL** (first demo → first of NDA/POC),
  and **total cycle time** (first demo → close).
- **Caveat / recent fix:** if a "demo" activity is logged *after* a later
  milestone (out-of-order CRM data), the elapsed time would go negative — these
  are now shown as blank rather than a misleading negative number. Source:
  `analytics/lifecycle.py → build_deal_stage_milestones`.

### Completed stage residencies  (`rpt_deal_stage_time_detail`)
**Q: For every finished stage stint, was it faster or slower than benchmark?**
- One row per completed stage residency with days-in-stage vs the won-deal
  median/p90 benchmark and an **outlier** flag (beyond p90). Source:
  `build_deal_stage_time_detail`.

---

## F. Attribution & accounts — Pages 4

### Source attribution  (`rpt_source_attribution`)
**Q: Which channels / campaigns produce the best pipeline?**
- Per pipeline × source channel × campaign: total/won/open/stalled deal counts,
  pipeline & won value, **win rate = Won ÷ (Won + Lost)**, average won deal size.
  Source: `analytics/progression.py → build_source_attribution`.

### Company / account profile  (`rpt_company_deal_profile`)
**Q: What kind of companies are we selling to?**
- Each deal enriched with its company's industry, country, employee-count
  **segment** (SMB <50 / Mid-Market <500 / Enterprise <5000 / Large Enterprise)
  and **revenue tier** (<$1M / $1–10M / $10–100M / $100M+).
- Company and current country come from `dim_deal_geography`: direct deal-company
  association first, then a unique activity-company candidate only. Multiple
  activity-company candidates remain ambiguous instead of selecting one.
- Country keeps the raw HubSpot value and a controlled normalized label. Missing
  association, ambiguous association, missing company record, and missing country
  remain separate quality statuses; `rpt_deal_geography_coverage` publishes the
  resulting current coverage.

---

## G. Activity & engagement

| Table | Business question |
|-------|-------------------|
| `rpt_deal_activity_metrics` | One row per deal: what 2026 CRM execution was logged, how many documented customer touches occurred, what was booked/scheduled/completed, and when was the last genuine touch? Won/Lost activity is capped at the close date; zero-activity deals remain present. |
| `rpt_deal_last_activity` | Per current open/stalled deal: last **documented customer touch**, days since, 30-day touch count, and health — Active (≤7d) / Warm (8–14d) / Going Cold (>14d) / No Documented Touch. |
| `rpt_activity_summary` | Zero-filled week × activity type: what CRM records were created versus what work occurred, including calls completed, emails sent/incoming, meetings booked/scheduled/completed, and direct/inferred/ambiguous/unlinked deal attribution. |
| `rpt_activity_by_stage` | Activity matched to the historical deal-stage interval active at event time—not the deal's current stage. Shows stage population, touch rate, work mix, true customer touches, and explicit unmatched-stage coverage. |
| `rpt_win_loss_activities` | Comparable 2026 outcome cohorts. Won/Lost deals closed in 2026 use activity on/before close; Open/Stalled deals use 2026 activity through today. Averages include zero-activity deals. |
| `rpt_engagement_correlation` | For Won/Lost deals closed in 2026, closed win rate by documented customer-touch band (0, 1–2, 3–5, 6–10, 11+), with small-sample flags. This is descriptive association, not causal proof. |

Activity semantics:

- **CRM record created** uses HubSpot object `createdAt`; it measures logging/productivity.
- **Customer touch** is deliberately stricter: completed call, sent/incoming email,
  or meeting outcome `COMPLETED`. Notes and tasks measure CRM execution but do not
  make a deal look customer-engaged.
- **Scheduled meeting** uses meeting start and excludes canceled/rescheduled;
  **booked meeting** uses record creation; **completed meeting** requires the
  explicit HubSpot outcome.
- Deal attribution is conservative: one direct deal is high confidence; a unique
  company/contact-company deal is inferred; multiple candidates remain ambiguous;
  everything else remains unlinked.

Sources: `analytics/pipeline.py`, `analytics/progression.py`, and
`etl/activities.py`.

---

## H. Trend & movement

### Weekly deal and country movement
`rpt_weekly_deal_movement_summary` provides one moved deal per week with its
ordered weekly stage path, 2026-through-today path, current USD amount, and the
last historical amount-at-change when HubSpot history contains it. Current value
never fills a missing historical value. `rpt_weekly_country_summary` provides the
zero-filled week × pipeline × current-country aggregate and reconciles to the
pipeline-level weekly summary. The notebook Top X view applies its filters first
and then ranks moved deals by current USD amount.

### Daily deal snapshot  (`rpt_deals_snapshot`)
**Q: How many deals & $ sit in each stage each day?** A dated nightly snapshot
per pipeline × stage. Kept as history specifically to power the week-over-week
delta below.

### Week-over-week pipeline delta  (`rpt_pipeline_delta`) — Overview
**Q: What moved in the last 7 days?** Today's deal counts and value per
pipeline × stage versus the snapshot from ~7 days ago, with absolute and %
change. Needs at least 7 days of snapshot history to populate. Source:
`build_pipeline_delta`.

---

See [data-quality.md](data-quality.md) for the checks that decide whether a
night's data is trustworthy enough to publish.
