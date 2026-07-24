"""
etl/associations.py — Fetch company associations for deals and contacts.
Run after deals/contacts ETL to link entities to companies.
"""

import requests

from core.config import HUBSPOT_API_URL, HUBSPOT_ACCESS_TOKEN
from core.db import execute_sql, get_conn

_HEADERS = {
    "Authorization": f"Bearer {HUBSPOT_ACCESS_TOKEN}",
    "Content-Type": "application/json",
}


def _parse_association_results(payload: dict) -> dict:
    """Parse HubSpot v4 batch results (`from.id` -> `to[].toObjectId`)."""
    result = {}
    for item in payload.get("results", []):
        from_id = item.get("from", {}).get("id") or item.get("id")
        targets = item.get("to", [])
        if not from_id or not targets:
            continue
        to_id = targets[0].get("toObjectId") or targets[0].get("id")
        if to_id:
            result[str(from_id)] = str(to_id)
    return result


def fetch_deal_companyAssociations() -> dict:
    """Fetch company associations for all deals."""
    print("\n=== Fetching Deal → Company Associations ===")

    deals = execute_sql("SELECT id FROM deals", fetch=True)
    if not deals:
        print("  No deals found")
        return {}

    deal_ids = [str(d[0]) for d in deals]
    assoc_map = {}

    for i in range(0, len(deal_ids), 100):
        batch = deal_ids[i : i + 100]
        url = f"{HUBSPOT_API_URL}/crm/v4/associations/deals/companies/batch/read"
        payload = {"inputs": [{"id": bid} for bid in batch]}

        resp = requests.post(url, headers=_HEADERS, json=payload, timeout=60)
        if resp.status_code in (200, 207):
            assoc_map.update(_parse_association_results(resp.json()))
        else:
            print(f"  Warning: batch {i // 100 + 1}: HTTP {resp.status_code}")

    print(f"  Found {len(assoc_map)} deal→company associations")
    return assoc_map


def fetch_contact_companyAssociations() -> dict:
    """Fetch company associations for all contacts."""
    print("\n=== Fetching Contact → Company Associations ===")

    contacts = execute_sql("SELECT id FROM contacts", fetch=True)
    if not contacts:
        print("  No contacts found")
        return {}

    contact_ids = [str(c[0]) for c in contacts]
    assoc_map = {}

    for i in range(0, len(contact_ids), 100):
        batch = contact_ids[i : i + 100]
        url = f"{HUBSPOT_API_URL}/crm/v4/associations/contacts/companies/batch/read"
        payload = {"inputs": [{"id": bid} for bid in batch]}

        resp = requests.post(url, headers=_HEADERS, json=payload, timeout=60)
        if resp.status_code in (200, 207):
            assoc_map.update(_parse_association_results(resp.json()))
        else:
            print(f"  Warning: batch {i // 100 + 1}: HTTP {resp.status_code}")

    print(f"  Found {len(assoc_map)} contact→company associations")
    return assoc_map


def update_deal_associations(deal_to_company: dict):
    """Update deals with company_id."""
    if not deal_to_company:
        print("  No deal→company associations to update")
        return

    with get_conn() as conn:
        for deal_id, company_id in deal_to_company.items():
            if company_id:
                conn.execute(
                    "UPDATE deals SET company_id = ? WHERE id = ?",
                    [company_id, deal_id],
                )

    print(
        f"  Updated {len([v for v in deal_to_company.values() if v])} deals with company_id"
    )


def update_contact_associations(contact_to_company: dict):
    """Update contacts with company_id."""
    if not contact_to_company:
        print("  No contact→company associations to update")
        return

    with get_conn() as conn:
        for contact_id, company_id in contact_to_company.items():
            if company_id:
                conn.execute(
                    "UPDATE contacts SET company_id = ? WHERE id = ?",
                    [company_id, contact_id],
                )

    print(
        f"  Updated {len([v for v in contact_to_company.values() if v])} contacts with company_id"
    )


def run_etl():
    print("=" * 50)
    print("Associations ETL: Link deals/contacts to companies")
    print("=" * 50)

    deal_to_company = fetch_deal_companyAssociations()
    update_deal_associations(deal_to_company)

    contact_to_company = fetch_contact_companyAssociations()
    update_contact_associations(contact_to_company)

    total = len(deal_to_company) + len(contact_to_company)
    print(f"\nTotal associations linked: {total}")
    print("=" * 50)


if __name__ == "__main__":
    run_etl()
