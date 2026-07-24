#!/usr/bin/env python3
"""
Contacts ETL - Fetches contacts from HubSpot
"""
import os
import requests
import duckdb
from typing import Optional

HUBSPOT_API_URL = "https://api.hubapi.com"
DB_FILE = "hubspot_deals.duckdb"

CONTACT_PROPERTIES = [
    "email", "firstname", "lastname", "phone", "company",
    "jobtitle", "hs_lead_status", "hs_lead_score",
    "lifecyclestage", "hubspot_owner_id", "createdate", "lastmodifieddate"
]


def get_access_token() -> str:
    token = os.environ.get("HUBSPOT_ACCESS_TOKEN")
    if not token:
        raise ValueError("HUBSPOT_ACCESS_TOKEN not set")
    return token


def init_contacts_table():
    """Create contacts table in DuckDB."""
    con = duckdb.connect(DB_FILE)
    
    con.execute("""
        CREATE TABLE IF NOT EXISTS contacts (
            id VARCHAR PRIMARY KEY,
            email VARCHAR,
            firstname VARCHAR,
            lastname VARCHAR,
            full_name VARCHAR,
            phone VARCHAR,
            company VARCHAR,
            company_id VARCHAR,
            jobtitle VARCHAR,
            hs_lead_status VARCHAR,
            hs_lead_score VARCHAR,
            lifecyclestage VARCHAR,
            hubspot_owner_id VARCHAR,
            createdate VARCHAR,
            lastmodifieddate VARCHAR,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    con.close()


def get_associations(obj_type: str, obj_id: str, access_token: str) -> dict:
    """Get associations for a contact."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    
    associations = {"company_id": None}
    
    try:
        response = requests.get(
            f"{HUBSPOT_API_URL}/crm/v3/objects/{obj_type}/{obj_id}/associations/company",
            headers=headers
        )
        if response.status_code == 200:
            data = response.json()
            results = data.get("results", [])
            if results:
                associations["company_id"] = results[0].get("id")
    except Exception:
        pass
    
    return associations


def fetch_contacts_page(access_token: str, after_cursor: Optional[str] = None) -> tuple:
    """Fetch a page of contacts."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    
    params = {
        "properties": ",".join(CONTACT_PROPERTIES),
        "limit": 100,
        "after": after_cursor,
        "archived": "false",
    }
    
    response = requests.get(
        f"{HUBSPOT_API_URL}/crm/v3/objects/contacts",
        headers=headers,
        params=params
    )
    
    if response.status_code != 200:
        print(f"Error fetching contacts: {response.status_code} - {response.text}")
        return [], None
    
    data = response.json()
    results = data.get("results", [])
    
    paging = data.get("paging")
    next_cursor = paging.get("next", {}).get("after") if paging else None
    
    return results, next_cursor


def transform_contact(contact: dict, access_token: str) -> dict:
    """Transform contact to database format."""
    props = contact.get("properties", {})
    contact_id = contact.get("id")
    
    associations = {"company_id": None}
    
    firstname = props.get("firstname", "")
    lastname = props.get("lastname", "")
    full_name = f"{firstname} {lastname}".strip() if firstname or lastname else None
    
    return {
        "id": contact_id,
        "email": props.get("email"),
        "firstname": firstname,
        "lastname": lastname,
        "full_name": full_name,
        "phone": props.get("phone"),
        "company": props.get("company"),
        "company_id": associations.get("company_id"),
        "jobtitle": props.get("jobtitle"),
        "hs_lead_status": props.get("hs_lead_status"),
        "hs_lead_score": props.get("hs_lead_score"),
        "lifecyclestage": props.get("lifecyclestage"),
        "hubspot_owner_id": props.get("hubspot_owner_id"),
        "createdate": props.get("createdate"),
        "lastmodifieddate": props.get("lastmodifieddate"),
    }


def merge_contacts(contacts: list[dict]) -> int:
    """Merge contacts into DuckDB."""
    if not contacts:
        return 0
    
    con = duckdb.connect(DB_FILE)
    
    count = 0
    for contact in contacts:
        existing = con.execute("SELECT id FROM contacts WHERE id = ?", [contact["id"]]).fetchone()
        
        if existing:
            cols = ", ".join([f"{k} = EXCLUDED.{k}" for k in contact.keys()])
            cols += ", updated_at = NOW()"
            
            con.execute(f"""
                INSERT INTO contacts ({', '.join(contact.keys())})
                VALUES ({', '.join(['?' for _ in contact])})
                ON CONFLICT (id) DO UPDATE SET {cols}
            """, list(contact.values()))
        else:
            cols = ", ".join(contact.keys())
            placeholders = ", ".join(['?' for _ in contact])
            
            con.execute(f"""
                INSERT INTO contacts ({cols})
                VALUES ({placeholders})
            """, list(contact.values()))
        count += 1
    
    con.close()
    return count


def run_etl(full_refresh: bool = False):
    """Run contacts ETL."""
    print("=" * 50)
    print("Starting Contacts ETL...")
    print("=" * 50)
    
    init_contacts_table()
    
    access_token = get_access_token()
    
    all_contacts = []
    cursor = None
    page_count = 0
    
    while True:
        results, cursor = fetch_contacts_page(access_token, cursor)
        
        if not results:
            break
        
        for r in results:
            transformed = transform_contact(r, access_token)
            all_contacts.append(transformed)
        
        page_count += 1
        print(f"  Page {page_count}: {len(results)} contacts")
        
        if not cursor:
            break
    
    if all_contacts:
        count = merge_contacts(all_contacts)
        print(f"Merged {count} contacts")
    else:
        print("No contacts to merge")
    
    con = duckdb.connect(DB_FILE)
    total = con.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]
    con.close()
    
    print(f"\nTotal contacts in DB: {total}")
    print("=" * 50)
    
    return total


if __name__ == "__main__":
    import sys
    full = "--full" in sys.argv
    run_etl(full_refresh=full)
