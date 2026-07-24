"""
etl/owners.py — HubSpot owners → dim_owners.

Resolves the raw deal_owner ids carried on deals into human-readable names for the
dashboard filters and rpt_owner_performance. Full-refresh: dim_owners is small and
the API returns the complete set in a page or two. Adds a synthetic 'Unassigned'
row so deals with a null/unmatched owner stay visible in filters and leaderboards.
"""

import time
import requests

from core.config import HUBSPOT_API_URL, HUBSPOT_ACCESS_TOKEN
from core.db import truncate_and_insert, execute_sql

UNASSIGNED_ID = "__unassigned__"

_HEADERS = {
    "Authorization": f"Bearer {HUBSPOT_ACCESS_TOKEN}",
    "Content-Type": "application/json",
}


def _fetch_page(after_cursor):
    params = {"limit": 100}
    if after_cursor:
        params["after"] = after_cursor
    resp = requests.get(
        f"{HUBSPOT_API_URL}/crm/v3/owners",
        headers=_HEADERS,
        params=params,
        timeout=60,
    )
    if resp.status_code != 200:
        print(f"  Error fetching owners: {resp.status_code}")
        return [], None
    data = resp.json()
    paging = data.get("paging")
    cursor = paging.get("next", {}).get("after") if paging else None
    return data.get("results", []), cursor


def _transform(owner: dict) -> dict:
    first = (owner.get("firstName") or "").strip()
    last = (owner.get("lastName") or "").strip()
    name = (f"{first} {last}").strip() or owner.get("email") or f"Owner {owner['id']}"
    return {
        "owner_id": str(owner["id"]),
        "name": name,
        "email": owner.get("email"),
        "is_active": not owner.get("archived", False),
    }


def run_etl(full_refresh: bool = False):
    print("\n=== Owners ETL ===")
    raw, cursor, page = [], None, 0
    while True:
        results, cursor = _fetch_page(cursor)
        if not results:
            break
        raw.extend(results)
        page += 1
        print(f"  Page {page}: {len(results)} owners")
        if not cursor:
            break
        time.sleep(0.1)

    # Don't wipe dim_owners on a transient API failure (403/5xx → raw empty):
    # a full-refresh truncate would leave only the Unassigned row and silently
    # degrade every owner join/filter. Keep the prior table, ensure Unassigned.
    if not raw:
        execute_sql(
            "INSERT INTO dim_owners (owner_id, name, email, is_active) "
            "SELECT ?, 'Unassigned', NULL, FALSE "
            "WHERE NOT EXISTS (SELECT 1 FROM dim_owners WHERE owner_id = ?)",
            (UNASSIGNED_ID, UNASSIGNED_ID),
        )
        existing = execute_sql("SELECT COUNT(*) FROM dim_owners", fetch=True)
        print(f"  No owners fetched — kept existing dim_owners "
              f"({existing[0][0] if existing else 0} rows)")
        return 0

    rows = [_transform(o) for o in raw]
    rows.append(
        {"owner_id": UNASSIGNED_ID, "name": "Unassigned", "email": None, "is_active": False}
    )
    count = truncate_and_insert("dim_owners", rows)
    print(f"Loaded {count} owners (incl. Unassigned)")
    return len(raw)


if __name__ == "__main__":
    run_etl()
