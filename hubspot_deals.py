#!/usr/bin/env python3
"""
Pull deals from HubSpot CRM for the last 2 years.
"""

import os
import requests
from typing import Optional
import csv
from datetime import datetime, timedelta

HUBSPOT_API_URL = "https://api.hubapi.com"
DEFAULT_PROPERTIES = [
    "dealname",
    "amount",
    "dealstage",
    "pipeline",
    "closedate",
    "createdate",
    "hs_lastmodifieddate",
    "hs_object_id",
    "deal_owner",
    "deal_currency",
    "hs_forecast_amount",
    "probability",
    "notes_last_updated",
    "hs_num_target_accounts",
    "hs_all_collaborator_owner_ids",
]


def get_access_token():
    """Get HubSpot access token from environment or prompt user."""
    token = os.environ.get("HUBSPOT_ACCESS_TOKEN")
    if not token:
        raise ValueError(
            "HUBSPOT_ACCESS_TOKEN environment variable not set. "
            "Please set it with your HubSpot private app access token."
        )
    return token


def get_deals_created_after(access_token: str, start_date: datetime, properties: Optional[list[str]] = None, include_history: bool = True) -> list[dict]:
    """
    Fetch all deals created after a specific date using the Search API.
    Handles pagination automatically.
    """
    if properties is None:
        properties = DEFAULT_PROPERTIES

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    start_timestamp = int(start_date.timestamp() * 1000)
    deals = []
    after_cursor = None

    print(f"Fetching deals created after {start_date.strftime('%Y-%m-%d')}...")

    while True:
        payload = {
            "filterGroups": [
                {
                    "filters": [
                        {
                            "propertyName": "createdate",
                            "operator": "GT",
                            "value": start_timestamp
                        }
                    ]
                }
            ],
            "properties": properties,
            "propertiesWithHistory": ["dealstage"] if include_history else None,
            "limit": 100,
            "after": after_cursor,
            "sorts": [{"propertyName": "createdate", "direction": "ASCENDING"}]
        }
        
        if not include_history:
            payload["propertiesWithHistory"] = None

        response = requests.post(
            f"{HUBSPOT_API_URL}/crm/v3/objects/deals/search",
            headers=headers,
            json=payload
        )

        if response.status_code != 200:
            print(f"Error: API returned status {response.status_code}")
            print(response.text)
            break

        data = response.json()
        results = data.get("results", [])
        
        if not results:
            break

        deals.extend(results)
        print(f"Fetched {len(results)} deals (total: {len(deals)})")

        paging = data.get("paging")
        if paging and paging.get("next"):
            after_cursor = paging["next"]["after"]
        else:
            break

    return deals


def export_to_csv(deals: list[dict], output_file: str, include_history: bool = True):
    """Export deals to a CSV file."""
    if not deals:
        print("No deals to export.")
        return

    fieldnames = list(deals[0].get("properties", {}).keys())
    fieldnames.insert(0, "id")
    fieldnames.insert(1, "createdAt")
    
    history_data = []
    
    if include_history:
        for deal in deals:
            properties = deal.get("properties", {})
            if "dealstage" in properties and isinstance(properties["dealstage"], list):
                for i, stage_entry in enumerate(properties["dealstage"]):
                    history_row = {
                        "deal_id": deal.get("id"),
                        "dealname": properties.get("dealname"),
                        "stage": stage_entry.get("value"),
                        "timestamp": stage_entry.get("timestamp"),
                    }
                    history_data.append(history_row)
        
        if history_data:
            history_file = output_file.replace(".csv", "_stage_history.csv")
            with open(history_file, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=["deal_id", "dealname", "stage", "timestamp"])
                writer.writeheader()
                writer.writerows(history_data)
            print(f"Exported stage history ({len(history_data)} records) to {history_file}")

    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()

        for deal in deals:
            row = {"id": deal.get("id"), "createdAt": deal.get("createdAt")}
            props = deal.get("properties", {})
            for key in props:
                if isinstance(props[key], list):
                    row[key] = str(props[key][0]) if props[key] else ""
                else:
                    row[key] = props[key]
            writer.writerow(row)

    print(f"Exported {len(deals)} deals to {output_file}")


def main():
    access_token = get_access_token()
    
    start_date = datetime.now() - timedelta(days=730)
    
    output_file = f"hubspot_deals_{datetime.now().strftime('%Y%m%d')}.csv"
    
    deals = get_deals_created_after(access_token, start_date)
    
    export_to_csv(deals, output_file)
    
    print(f"\nDone! Retrieved {len(deals)} deals from the last 2 years.")


if __name__ == "__main__":
    main()
