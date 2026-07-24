# RevOps — HubSpot Pipeline Analytics

**Note:** This is a portfolio project featuring a sanitized version of a production
RevOps pipeline. Product/company names and customer data have been anonymized;
the original was built at a fintech/payments company for a multi-country Southeast
Asian sales operation.

End-to-end RevOps stack for a HubSpot CRM: pull deals/contacts/companies/activities
out of HubSpot, land them in **DuckDB**, run data-quality checks, build analytics
report tables, and serve everything through a **Streamlit** dashboard.

> Single-file analytical DB (`hubspot_deals.duckdb`). Pipeline writes it; the
> dashboard reads it `read_only` so the two never collide.

---

## Architecture

```
HubSpot API
    │  (etl/)
    ▼
deals · contacts · companies · activities · associations   ──►  hubspot_deals.duckdb
    │
    │  dim_stage  ◄── definitions/stages.yml  (single source of truth for stages)
    ▼
data quality (src/revops/quality)  ──►  dq_deal_flags · dq_scorecard
    │
    ▼
analytics (analytics/)  ──►  rpt_* report tables
    │
    ▼
Streamlit (streamlit_app.py + dashboard_app/ + pages/)   ──►  read-only views
```

### Layers

| Path | Role |
|------|------|
| `etl/` | HubSpot → DuckDB extractors and governed dimensions (deals, contacts, companies, activities, associations, geography, stage_history) |
| `definitions/stages.yml` | **Stage taxonomy** — every pipeline, stage_id, canonical funnel order, and class (`open\|won\|lost\|stalled`). Single source of truth. |
| `tools/generate_stages_yml.py` | Regenerates `stages.yml` from the HubSpot pipelines API |
| `src/revops/core/models.py` | Builds the `dim_stage` table from `stages.yml` |
| `src/revops/quality/` | YAML-defined data-quality checks → scorecard + per-deal flags |
| `analytics/` | Report-table builders: pipeline health, progression, lifecycle, velocity, GTM enrichment |
| `dashboard_app/` | Streamlit support package: `data` (read-only DuckDB), `metrics`, `charts`, `labels`, `filters` |
| `streamlit_app.py` + `pages/` | The dashboard — overview, pipeline, velocity, forecast, rep, data quality, deal risk, ad-hoc, and weekly management views |
| `run_pipeline.py` | CLI orchestrator for the full pipeline |

---

## The `dim_stage` model (important)

Deal stage classification is driven by `definitions/stages.yml` → `dim_stage`, **not**
by string matching on stage names. Every analytics builder and the dashboard join
deals to `dim_stage` to decide won / lost / open / stalled.

**Join on `stage_id` ALONE — never `(stage_id, pipeline)`.** `stage_id` is the
globally-unique PK; `deals.pipeline` is a stale/renamed label, so a 2-key join silently
drops deals onto a fallback. This is wired correctly in `dashboard_app/data.py:deals_base()`.

---

## Quick start

```bash
# install (editable, with dev tools)
pip install -e ".[dev]"

# configure credentials
cp .env.example .env        # set HUBSPOT_ACCESS_TOKEN

# run the full pipeline (HubSpot → DuckDB → report tables)
python run_pipeline.py            # incremental
python run_pipeline.py --full     # full refresh
python run_pipeline.py --only deals   # single stage

# launch the dashboard
streamlit run streamlit_app.py
```

Pipeline stage order (16 stages, from `run_pipeline.build_stages()`):
`dim_stage → dim_pipeline → owners → deals → activities → companies → contacts →
associations → geography → stage_history → normalize → quality → pipeline →
velocity → progression → lifecycle` → dashboard

---

## Dashboard notes

- **Read-only DB**: opens `hubspot_deals.duckdb` with `read_only=True`; queries cached 5 min.
- **`rpt_*` is the single source of truth.** Every dashboard KPI is **read straight
  from the `rpt_*` reporting tables** — nothing is recomputed in Python. Win rate =
  won/closed (pooled), forecast = rpt weighted (`hs_forecast` or amount×prob, 0.5
  default), pipeline = Σ open amount all come from `rpt_*`; parity tests guard the
  ratios. Where two figures differ (e.g. Overview "Win rate (closed)" vs Rep
  Leaderboard "(of all deals)") they are **two different rpt definitions**, labeled as
  such — not a dashboard-vs-rpt divergence.
- **Date filter = HubSpot deal create date** (`deals.createdate`), not the ETL snapshot.
  It is a date **range**, applied **month-granular** to the create-month-grained
  tables (`rpt_deals_monthly`, `rpt_funnel_monthly`) that drive Overview — a
  sub-month selection snaps to whole created-months. All-time aggregate `rpt_*`
  tables carry no create-date grain and stay sliceable only by pipeline/owner.

---

## Testing

```bash
pytest -m "not live"     # unit tests (no API / live DB)
pytest                   # include @live coverage tests
ruff check .             # lint (line-length 100)
```

---

## Stack

Python ≥3.11 · DuckDB · pandas · Streamlit · Plotly · PyYAML · requests
