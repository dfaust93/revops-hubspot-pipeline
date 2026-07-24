"""
etl/contacts.py — Incremental HubSpot contacts ETL → DuckDB.
Replaces contacts_etl.py.
"""

import time
import requests
from datetime import datetime
from typing import Optional

from core.config import HUBSPOT_API_URL, HUBSPOT_ACCESS_TOKEN
from core.db import bulk_upsert, set_watermark

CONTACT_PROPERTIES = [
    "email",
    "firstname",
    "lastname",
    "phone",
    "company",
    "jobtitle",
    "hs_lead_status",
    "hs_lead_score",
    "lifecyclestage",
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
        "properties": ",".join(CONTACT_PROPERTIES),
        "limit": 100,
        "archived": "false",
    }
    if after_cursor:
        params["after"] = after_cursor

    resp = requests.get(
        f"{HUBSPOT_API_URL}/crm/v3/objects/contacts",
        headers=_HEADERS,
        params=params,
        timeout=60,
    )
    if resp.status_code != 200:
        print(f"  Error fetching contacts: {resp.status_code}")
        return [], None

    data = resp.json()
    paging = data.get("paging")
    cursor = paging.get("next", {}).get("after") if paging else None
    return data.get("results", []), cursor


def _transform(contact: dict) -> dict:
    props = contact.get("properties", {})

    def _ts(val):
        if not val:
            return None
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            return None

    firstname = props.get("firstname") or ""
    lastname = props.get("lastname") or ""
    full_name = f"{firstname} {lastname}".strip() or None

    return {
        "id": contact["id"],
        "email": props.get("email"),
        "firstname": firstname or None,
        "lastname": lastname or None,
        "full_name": full_name,
        "phone": props.get("phone"),
        "company": props.get("company"),
        "company_id": None,  # populated via association backfill if needed
        "jobtitle": props.get("jobtitle"),
        "hs_lead_status": props.get("hs_lead_status"),
        "hs_lead_score": props.get("hs_lead_score"),
        "lifecyclestage": props.get("lifecyclestage"),
        "hubspot_owner_id": props.get("hubspot_owner_id"),
        "createdate": _ts(props.get("createdate")),
        "lastmodifieddate": _ts(props.get("lastmodifieddate")),
    }


def run_etl(full_refresh: bool = False):
    print("\n=== Contacts ETL ===")
    raw, cursor, page = [], None, 0

    while True:
        results, cursor = _fetch_page(cursor)
        if not results:
            break
        raw.extend(results)
        page += 1
        print(f"  Page {page}: {len(results)} contacts")
        if not cursor:
            break
        time.sleep(0.1)

    if raw:
        rows = [_transform(c) for c in raw]
        count = bulk_upsert("contacts", rows, "id")
        print(f"Upserted {count} contacts")
    else:
        print("No contacts fetched")

    set_watermark("contacts")
    return len(raw)


if __name__ == "__main__":
    import sys

    run_etl(full_refresh="--full" in sys.argv)
