# Foundations — the rules every metric depends on

## 1. The stage taxonomy (the backbone)

HubSpot has ~186 distinct deal stages across 8 pipelines. Each one is mapped
**exactly once** to a business class in a governed lookup (`dim_stage`):

| Class | Meaning | # of stages |
|-------|---------|-------------|
| **Open** | Live deal, actively in play | 132 |
| **Stalled** | Open but not progressing — Ghosted / On-Hold / Awaiting / Inactive | 20 |
| **Won** | Closed-won (revenue booked) | 16 |
| **Lost** | Closed-lost | 18 |

Each stage also carries a **canonical order** (1, 2, 3 …) so stages from
differently-named pipelines line up on one funnel, and flags `is_terminal`
(deal is finished) and `is_legacy` (renamed/retired stage).

**Why this matters to the business:** before this taxonomy, "is the deal won?"
was answered by checking whether the stage name contained the word "won". That
mis-classified ~65 deals and made conversion math inconsistent. Now every report
asks the taxonomy, so the numbers agree with each other.

**Technical note:** deals are matched to the taxonomy on the stage's unique ID
alone, never on the pipeline name (pipeline names in HubSpot are stale/renamed
labels). Source: `analytics/pipeline.py` (the `DEALS_CLS` block).

## 2. Won / Lost / Open / Stalled — used everywhere

Throughout the dashboard:
- **Open pipeline** = deals classified Open.
- **Closed** = Won **or** Lost.
- **Stalled** = a *subset* of "not closed" that is going nowhere; sometimes
  grouped with Open (e.g. forecasting still counts a stalled deal as
  potential revenue), sometimes excluded (e.g. stage-aging excludes it as a
  distinct lifecycle state). Each metric below states which.

## 3. Win rate has two official definitions (by design)

| Name on dashboard | Formula | Use |
|-------------------|---------|-----|
| **Win rate (closed)** | Won ÷ (Won + Lost) | "Of the deals we finished, what share did we win?" — the true competitive win rate. |
| **Win rate (of all deals)** | Won ÷ all deals (incl. still-open) | A rep-leaderboard volume metric; lower by construction because open deals sit in the denominator. |

These are **intentionally different** and labelled explicitly on the dashboard.
Do not compare one to the other.

## 4. Forecast weighting

A deal's forecasted value is taken in this priority order:
1. The rep's own forecast figure if they entered one (`hs_forecast_amount`); else
2. Deal amount × win probability; else
3. If probability is missing, **default to 50%**.

The **forecast population** is "not Won and not Lost" (Open **or** Stalled) — a
deliberately broad net so nothing in flight is dropped. Source:
`analytics/progression.py` (forecast builders) and `analytics/pipeline.py`
(monthly fact).

## 5. "Days in current stage"

Time a deal has sat in its present stage = today minus the date it **entered**
that stage, taken from the deal's stage-change history. If a deal has no history
record we fall back to its last-modified date as a proxy. This is *not* the same
as "days since the deal was created."

## 6. Snapshot vs. point-in-time tables

Some reporting tables are rebuilt fresh each night (current state only). Others
**append a dated snapshot each day** to preserve history (aging, velocity,
forecast detail, last-activity, deal counts). For the day-by-day snapshot
tables, the dashboard always shows the **latest** snapshot — older days are kept
only for trend/lookback (e.g. the week-over-week pipeline delta). If a view ever
shows a count that looks like a multiple of reality, the cause is almost always
a missing "latest snapshot only" filter.

## 7. Money is never pre-divided

Monthly facts store raw counts and sums (e.g. "won deals", "won value"), never
pre-computed ratios. The dashboard sums the window the user selected and divides
itself. This is why filtering any date range still produces a correct win rate
or average.

## 8. Currency — non-USD value is FX-normalized to USD

Every **dollar figure** on the dashboard (pipeline value, won/lost value,
forecast, deal-size averages) is denominated in **USD**. The `normalize` stage
(`run_pipeline._fx_normalize`) converts any non-USD deal `amount` to a USD
equivalent using a rate table (`definitions/fx_rates.yml`), relabels
`deal_currency = 'USD'`, and preserves the raw values in
`deals.amount_original` / `deals.currency_original`. USD (and blank — HubSpot's
account default is USD) deals pass through untouched.

> ⚠️ **FX rate is a mid-market snapshot, not a finance-blessed rate.** The rates
> in `definitions/fx_rates.yml` (currently `IDR: 16230`, ~mid-market mid-2026) are
> an **interim** value pending finance sign-off. Update `as_of` + the rate when
> finance confirms. Note the conversion is idempotent by design (guarded on
> `amount_original IS NULL`), so **changing a rate does not retroactively
> re-convert** an already-converted deal — reset `amount` from `amount_original`
> first if a rate is corrected.

A non-USD deal whose currency has **no** configured rate is left **unconverted on
purpose** so the `deal_currency_mixed_pipeline` data-quality check fails loud —
that surfaces "add a rate" rather than silently mixing currencies in a sum.

**Why this matters (illustrative example):** a multi-currency portfolio can produce large distortions.
One non-USD deal booked in a high-ratio foreign currency (≈ 250M units ≈ $15k USD) was previously
being summed at face value (~$250M), inflating the headline open pipeline **by ~$250M**. After
FX-normalization it folds back in at its true ~$15k value. (Earlier, such deals were *quarantined*
— value columns blanked — which removed the distortion but also hid the real deal economics;
FX-normalization supersedes that.) Source: the `amount_usd` / `hs_forecast_amount_usd` columns in
`analytics/pipeline.py` (the `DEALS_CLS` block), which key off `deal_currency = 'USD'` and so
include the deal once normalized.
