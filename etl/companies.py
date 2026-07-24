"""
etl/companies.py — Full-refresh HubSpot companies ETL → DuckDB.
Replaces companies_etl.py.
"""

import time
import requests
from datetime import datetime
from typing import Optional

from core.config import HUBSPOT_API_URL, HUBSPOT_ACCESS_TOKEN
from core.db import bulk_upsert, set_watermark

COMPANY_PROPERTIES = [
    "name",
    "domain",
    "industry",
    "annualrevenue",
    "numberofemployees",
    "city",
    "state",
    "country",
    "phone",
    "hs_lead_status",
    "hubspot_owner_id",
    "createdate",
    "lastmodifieddate",
]

_HEADERS = {
    "Authorization": f"Bearer {HUBSPOT_ACCESS_TOKEN}",
    "Content-Type": "application/json",
}


def _fetch_page(after_cursor: Optional[str]) -> tuple:
    params = {
        "properties": ",".join(COMPANY_PROPERTIES),
        "limit": 100,
        "archived": "false",
    }
    if after_cursor:
        params["after"] = after_cursor

    resp = requests.get(
        f"{HUBSPOT_API_URL}/crm/v3/objects/companies",
        headers=_HEADERS,
        params=params,
        timeout=60,
    )
    if resp.status_code != 200:
        print(f"  Error fetching companies: {resp.status_code}")
        return [], None

    data = resp.json()
    paging = data.get("paging")
    cursor = paging.get("next", {}).get("after") if paging else None
    return data.get("results", []), cursor


def _transform(company: dict) -> dict:
    props = company.get("properties", {})

    def _ts(val):
        if not val:
            return None
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            return None

    def _num(val, cast=float):
        try:
            return cast(val) if val else None
        except Exception:
            return None

    return {
        "id": company["id"],
        "name": props.get("name"),
        "domain": props.get("domain"),
        "industry": props.get("industry"),
        "annualrevenue": _num(props.get("annualrevenue")),
        "numberofemployees": _num(props.get("numberofemployees"), int),
        "city": props.get("city"),
        "state": props.get("state"),
        "country": props.get("country"),
        "phone": props.get("phone"),
        "hs_lead_status": props.get("hs_lead_status"),
        "hubspot_owner_id": props.get("hubspot_owner_id"),
        "createdate": _ts(props.get("createdate")),
        "lastmodifieddate": _ts(props.get("lastmodifieddate")),
    }


def run_etl(full_refresh: bool = False):
    print("\n=== Companies ETL ===")
    raw, cursor, page = [], None, 0

    while True:
        results, cursor = _fetch_page(cursor)
        if not results:
            break
        raw.extend(results)
        page += 1
        print(f"  Page {page}: {len(results)} companies")
        if not cursor:
            break
        time.sleep(0.1)

    if raw:
        rows = [_transform(c) for c in raw]
        count = bulk_upsert("companies", rows, "id")
        print(f"Upserted {count} companies")
    else:
        print("No companies fetched")

    set_watermark("companies")
    return len(raw)


if __name__ == "__main__":
    run_etl()
