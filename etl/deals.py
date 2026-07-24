"""
etl/deals.py — Incremental HubSpot deals ETL → DuckDB.
Replaces hubspot_etl.py.
"""

import os
import sys
import time
import requests
from datetime import datetime, timedelta
from typing import Optional

from core.config import HUBSPOT_API_URL, HUBSPOT_ACCESS_TOKEN
from core.db import bulk_upsert, get_watermark, set_watermark

# Stage/pipeline resolution now comes from definitions/stages.yml (the live
# taxonomy incl. renamed/new pipelines) — core/config.py's PIPELINE_STAGES
# predates the portal restructure and mislabels 44% of deals as 'Unknown'.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from revops.config import load_stages  # noqa: E402

_TAXONOMY = load_stages()

DEFAULT_PROPERTIES = [
    "dealname",
    "amount",
    "dealstage",
    "pipeline",
    "closedate",
    "createdate",
    "hs_lastmodifieddate",
    "hs_object_id",
    # NB: HubSpot's real property names — "deal_owner"/"probability"/"deal_currency"
    # don't exist in HubSpot and silently return NULL (caught by DQ checks).
    "hubspot_owner_id",
    "deal_currency_code",
    "hs_forecast_amount",
    "hs_deal_stage_probability",
    "hs_analytics_source",
    "hs_first_touch_converting_campaign",
    "hs_last_touch_converting_campaign",
    "channel",
    "is_won",
    "is_closed",
    "is_loss",
    "applicable_loan_products",
]

_HEADERS = {
    "Authorization": f"Bearer {HUBSPOT_ACCESS_TOKEN}",
    "Content-Type": "application/json",
}


def _get_deals_page(
    after_cursor: Optional[str], start_date: Optional[datetime]
) -> tuple:
    payload: dict = {"properties": DEFAULT_PROPERTIES, "limit": 100}
    if after_cursor:
        payload["after"] = after_cursor
    if start_date:
        payload["filterGroups"] = [
            {
                "filters": [
                    {
                        "propertyName": "hs_lastmodifieddate",
                        "operator": "GT",
                        "value": int(start_date.timestamp() * 1000),
                    }
                ]
            }
        ]

    resp = requests.post(
        f"{HUBSPOT_API_URL}/crm/v3/objects/deals/search",
        headers=_HEADERS,
        json=payload,
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"HubSpot API error {resp.status_code}: {resp.text}")

    data = resp.json()
    paging = data.get("paging")
    cursor = paging.get("next", {}).get("after") if paging else None
    return data.get("results", []), cursor


def _transform(deal: dict) -> dict:
    props = deal.get("properties", {})
    stage_id = str(props.get("dealstage") or "")
    resolved = _TAXONOMY.stage_by_id(stage_id)
    if resolved:
        pipeline, stage = resolved
        stage_name = stage.name
    else:
        pipeline, stage_name = "Unknown", stage_id

    def _ts(val):
        if not val:
            return None
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            return None

    def _bool(val):
        if val is None:
            return None
        return str(val).lower() in ("true", "1", "yes")

    def _num(val):
        try:
            return float(val) if val else None
        except Exception:
            return None

    return {
        "id": deal["id"],
        "dealname": props.get("dealname"),
        "amount": _num(props.get("amount")),
        "dealstage": stage_id or None,
        "dealstage_name": stage_name or None,
        "pipeline": pipeline,
        "closedate": _ts(props.get("closedate")),
        "createdate": _ts(props.get("createdate")),
        "hs_lastmodifieddate": _ts(props.get("hs_lastmodifieddate")),
        "hs_object_id": props.get("hs_object_id"),
        "deal_owner": props.get("hubspot_owner_id"),
        "deal_currency": props.get("deal_currency_code"),
        "hs_forecast_amount": _num(props.get("hs_forecast_amount")),
        # hs_deal_stage_probability is 0–1; legacy column expects 0–100
        "probability": (
            _num(props.get("hs_deal_stage_probability")) * 100
            if _num(props.get("hs_deal_stage_probability")) is not None
            else None
        ),
        "hs_analytics_source": props.get("hs_analytics_source"),
        "hs_first_touch_converting_campaign": props.get(
            "hs_first_touch_converting_campaign"
        ),
        "hs_last_touch_converting_campaign": props.get(
            "hs_last_touch_converting_campaign"
        ),
        "channel": props.get("channel"),
        # is_won/is_closed/is_loss are NOT derived from the stage name here — the
        # normalize step (run_pipeline._normalize) populates them from
        # dim_stage by stage_id, the single source of truth. Seed FALSE so the
        # NOT NULL-free column has a deterministic pre-normalize value.
        "is_won": False,
        "is_closed": False,
        "is_loss": False,
        "applicable_loan_products": props.get("applicable_loan_products"),
    }


def run_etl(full_refresh: bool = False):
    print("\n=== Deals ETL ===")
    watermark = get_watermark("deals")

    if full_refresh or not watermark:
        start_date = datetime.now() - timedelta(days=730)
        print(f"Full refresh: fetching all deals since {start_date.date()}...")
    else:
        start_date = watermark - timedelta(minutes=5)
        print(f"Incremental: fetching deals modified since {watermark}...")

    raw, cursor, page = [], None, 0
    while True:
        results, cursor = _get_deals_page(cursor, start_date)
        if not results:
            break
        raw.extend(results)
        page += 1
        print(f"  Page {page}: {len(results)} deals")
        if not cursor:
            break
        time.sleep(0.1)

    if raw:
        rows = [_transform(d) for d in raw]
        count = bulk_upsert("deals", rows, "id")
        print(f"Upserted {count} deals")
    else:
        print("No deals to upsert")

    set_watermark("deals")
    return len(raw)


if __name__ == "__main__":
    import sys

    run_etl(full_refresh="--full" in sys.argv)
