# RevOps Reporting Logic — Business Guide

Plain-English explanation of every number on the RevOps dashboard: what it
means, how it is calculated, and what to watch out for. Written for a business
/ management audience — the SQL lives in the codebase; this folder translates it.

## Files
| File | Covers |
|------|--------|
| [foundations.md](foundations.md) | The deal-stage taxonomy that every metric depends on (Won / Open / Lost / Stalled), and the cross-cutting rules used everywhere. **Read this first.** |
| [business-logic.md](business-logic.md) | Each report table, grouped by dashboard page: business question → plain-English rule → caveats. |
| [data-quality.md](data-quality.md) | The data-quality checks that gate the pipeline, in business terms. |

## How the numbers are produced (one paragraph)
Every night the pipeline pulls deals, activities, companies and stage-change
history from HubSpot, classifies each deal's stage against a single governed
**stage taxonomy**, and rebuilds a set of reporting tables (`rpt_*`). The
Streamlit dashboard reads only those tables — it does no math of its own beyond
filtering. So "what the dashboard shows" is fully defined by the rules in this
folder.

## The golden rule
Every metric's definition of **Won / Lost / Open / Stalled** comes from the
**stage taxonomy** ([foundations.md](foundations.md)), never from guessing based
on a stage's name. Two deals in the same stage are always classified the same
way. This is the single most important thing to understand before reading any
individual metric.

## Source of truth
| Concept | Where it lives in code |
|---------|------------------------|
| Stage taxonomy | `dim_stage` table (built from `stages.yml`) |
| Core reporting tables | `analytics/pipeline.py` |
| Aging, forecast, attribution, accounts | `analytics/progression.py` |
| Dwell time, conversion, milestones | `analytics/lifecycle.py` |
| Deal-risk / velocity scoring | `analytics/velocity.py` |
| Data-quality checks | `src/revops/quality/checks.py` |
