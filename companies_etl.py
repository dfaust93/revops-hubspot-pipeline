#!/usr/bin/env python3
"""
Companies ETL - Fetches companies from HubSpot
"""
import os
import requests
import duckdb
from typing import Optional

HUBSPOT_API_URL = "https://api.hubapi.com"
DB_FILE = "hubspot_deals.duckdb"

COMPANY_PROPERTIES = [
    "name", "domain", "industry", "annualrevenue", "numberofemployees",
    "city", "state", "country", "phone", "hs_lead_status",
    "hubspot_owner_id", "createdate", "lastmodifieddate"
]


def get_access_token() -> str:
    token = os.environ.get("HUBSPOT_ACCESS_TOKEN")
    if not token:
        raise ValueError("HUBSPOT_ACCESS_TOKEN not set")
    return token


def init_companies_table():
    """Create companies table in DuckDB."""
    con = duckdb.connect(DB_FILE)
    
    con.execute("""
        CREATE TABLE IF NOT EXISTS companies (
            id VARCHAR PRIMARY KEY,
            name VARCHAR,
            domain VARCHAR,
            industry VARCHAR,
            annualrevenue DOUBLE,
            numberofemployees INTEGER,
            city VARCHAR,
            state VARCHAR,
            country VARCHAR,
            phone VARCHAR,
            hs_lead_status VARCHAR,
            hubspot_owner_id VARCHAR,
            createdate VARCHAR,
            lastmodifieddate VARCHAR,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    con.close()


def fetch_companies_page(access_token: str, after_cursor: Optional[str] = None) -> tuple:
    """Fetch a page of companies."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    
    params = {
        "properties": ",".join(COMPANY_PROPERTIES),
        "limit": 100,
        "after": after_cursor,
        "archived": "false",
    }
    
    response = requests.get(
        f"{HUBSPOT_API_URL}/crm/v3/objects/companies",
        headers=headers,
        params=params
    )
    
    if response.status_code != 200:
        print(f"Error fetching companies: {response.status_code} - {response.text}")
        return [], None
    
    data = response.json()
    results = data.get("results", [])
    
    paging = data.get("paging")
    next_cursor = paging.get("next", {}).get("after") if paging else None
    
    return results, next_cursor


def transform_company(company: dict) -> dict:
    """Transform company to database format."""
    props = company.get("properties", {})
    
    revenue = props.get("annualrevenue")
    if revenue:
        try:
            revenue = float(revenue)
        except:
            revenue = None
    else:
        revenue = None
    
    employees = props.get("numberofemployees")
    if employees:
        try:
            employees = int(employees)
        except:
            employees = None
    else:
        employees = None
    
    return {
        "id": company.get("id"),
        "name": props.get("name"),
        "domain": props.get("domain"),
        "industry": props.get("industry"),
        "annualrevenue": revenue,
        "numberofemployees": employees,
        "city": props.get("city"),
        "state": props.get("state"),
        "country": props.get("country"),
        "phone": props.get("phone"),
        "hs_lead_status": props.get("hs_lead_status"),
        "hubspot_owner_id": props.get("hubspot_owner_id"),
        "createdate": props.get("createdate"),
        "lastmodifieddate": props.get("lastmodifieddate"),
    }


def merge_companies(companies: list[dict]) -> int:
    """Merge companies into DuckDB."""
    if not companies:
        return 0
    
    con = duckdb.connect(DB_FILE)
    
    count = 0
    for company in companies:
        existing = con.execute("SELECT id FROM companies WHERE id = ?", [company["id"]]).fetchone()
        
        if existing:
            cols = ", ".join([f"{k} = EXCLUDED.{k}" for k in company.keys()])
            cols += ", updated_at = NOW()"
            
            con.execute(f"""
                INSERT INTO companies ({', '.join(company.keys())})
                VALUES ({', '.join(['?' for _ in company])})
                ON CONFLICT (id) DO UPDATE SET {cols}
            """, list(company.values()))
        else:
            cols = ", ".join(company.keys())
            placeholders = ", ".join(['?' for _ in company])
            
            con.execute(f"""
                INSERT INTO companies ({cols})
                VALUES ({placeholders})
            """, list(company.values()))
        count += 1
    
    con.close()
    return count


def run_etl(full_refresh: bool = False):
    """Run companies ETL."""
    print("=" * 50)
    print("Starting Companies ETL...")
    print("=" * 50)
    
    init_companies_table()
    
    access_token = get_access_token()
    
    all_companies = []
    cursor = None
    page_count = 0
    
    while True:
        results, cursor = fetch_companies_page(access_token, cursor)
        
        if not results:
            break
        
        for r in results:
            transformed = transform_company(r)
            all_companies.append(transformed)
        
        page_count += 1
        print(f"  Page {page_count}: {len(results)} companies")
        
        if not cursor:
            break
    
    if all_companies:
        count = merge_companies(all_companies)
        print(f"Merged {count} companies")
    else:
        print("No companies to merge")
    
    con = duckdb.connect(DB_FILE)
    total = con.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    con.close()
    
    print(f"\nTotal companies in DB: {total}")
    print("=" * 50)
    
    return total


if __name__ == "__main__":
    import sys
    full = "--full" in sys.argv
    run_etl(full_refresh=full)
