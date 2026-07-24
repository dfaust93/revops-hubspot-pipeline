"""
etl/company_enrich.py — Enrich companies with open data (Wikidata + OSM).
Domain-first matching + name fallback.
"""

import re
import requests
from datetime import datetime
from core.db import execute_sql, get_conn

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
OSM_NOMINATIM = "https://nominatim.openstreetmap.org/search"


def _clean_domain(domain: str) -> str:
    if not domain:
        return ""
    domain = domain.lower().strip()
    domain = re.sub(r"^https?://(www\.)?", "", domain)
    domain = re.sub(r"/.*$", "", domain)
    return domain


def _clean_name(name: str) -> str:
    if not name:
        return ""
    name = name.lower().strip()
    name = re.sub(
        r",?\s*(inc|llc|ltd|corp|co\.|corporation|incorporated|limited|company)\.?$",
        "",
        name,
    )
    name = re.sub(r"[^\w\s]", "", name)
    return name.strip()


def _query_wikidata(domain: str, name: str, country: str = None) -> dict:
    """Query Wikidata for company info by domain or name + country."""
    results = {}

    if domain:
        query = f"""
        SELECT ?company ?companyLabel ?industryLabel ?countryLabel ?hq ?employees ?website WHERE {{
          ?company wdt:P31 wd:Q783165.
          OPTIONAL {{ ?company wdt:P452 ?industry. }}
          OPTIONAL {{ ?company wdt:P17 ?country. }}
          OPTIONAL {{ ?company P159 ?hq. }}
          OPTIONAL {{ ?company P1128 ?employees. }}
          OPTIONAL {{ ?company P856 ?website. }}
          FILTER(?website = <https://{domain}> || ?website = <http://{domain}>)
        }} LIMIT 1
        """
        try:
            resp = requests.get(
                WIKIDATA_SPARQL,
                params={"query": query, "format": "json"},
                headers={"Accept": "application/sparql-results+json"},
                timeout=30,
            )
            if resp.status_code == 200:
                data = resp.json()
                for row in data.get("results", {}).get("bindings", []):
                    results = {
                        "wikidata_id": row.get("company", {})
                        .get("value", "")
                        .split("/")[-1],
                        "name": row.get("companyLabel", {}).get("value", ""),
                        "industry": row.get("industryLabel", {}).get("value", ""),
                        "hq_city": row.get("hq", {}).get("value", "").split("/")[-1]
                        if row.get("hq")
                        else "",
                        "country": row.get("countryLabel", {}).get("value", ""),
                        "employees": row.get("employees", {}).get("value", ""),
                        "website": row.get("website", {}).get("value", ""),
                        "match_method": "domain",
                    }
        except Exception as e:
            pass

    if not results and name:
        filters = []
        if country:
            filters.append(f'?countryLabel = "{country}"')

        query = f"""
        SELECT ?company ?companyLabel ?industryLabel ?countryLabel ?hq ?employees WHERE {{
          ?company wdt:P31 wd:Q783165.
          OPTIONAL {{ ?company wdt:P452 ?industry. }}
          OPTIONAL {{ ?company wdt:P17 ?country. }}
          OPTIONAL {{ ?company P159 ?hq. }}
          OPTIONAL {{ ?company P1128 ?employees. }}
          FILTER(CONTAINS(LCASE(?companyLabel), "{name}"))
          {'FILTER(?countryLabel = "' + country + '")' if country else ""}
        }} LIMIT 5
        """
        try:
            resp = requests.get(
                WIKIDATA_SPARQL,
                params={"query": query, "format": "json"},
                headers={"Accept": "application/sparql-results+json"},
                timeout=30,
            )
            if resp.status_code == 200:
                data = resp.json()
                for row in data.get("results", {}).get("bindings", [])[:1]:
                    results = {
                        "wikidata_id": row.get("company", {})
                        .get("value", "")
                        .split("/")[-1],
                        "name": row.get("companyLabel", {}).get("value", ""),
                        "industry": row.get("industryLabel", {}).get("value", ""),
                        "hq_city": row.get("hq", {}).get("value", "").split("/")[-1]
                        if row.get("hq")
                        else "",
                        "country": row.get("countryLabel", {}).get("value", ""),
                        "employees": row.get("employees", {}).get("value", ""),
                        "match_method": "name" + ("+country" if country else ""),
                    }
        except Exception as e:
            pass

    return results


def _query_osm(city: str, country: str = None) -> dict:
    """Normalize geo via OSM."""
    if not city:
        return {}

    params = {"q": city, "format": "json", "limit": 1}
    if country:
        params["countrycodes"] = country

    try:
        resp = requests.get(OSM_NOMINATIM, params=params, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            if data:
                return {
                    "osm_city": data[0].get("name", ""),
                    "osm_country": data[0]
                    .get("address", {})
                    .get("country_code", "")
                    .upper(),
                    "osm_lat": data[0].get("lat", ""),
                    "osm_lon": data[0].get("lon", ""),
                }
    except:
        pass
    return {}


def enrich_companies():
    """Main enrichment: query wikidata + osm for all companies."""
    print("\n=== Company Enrichment: Wikidata + OSM ===")

    companies = execute_sql(
        "SELECT id, name, domain, city, country FROM companies WHERE domain IS NOT NULL AND domain != ''",
        fetch=True,
    )
    print(f"  Companies to enrich: {len(companies)}")

    enriched = []
    for i, (cid, name, domain, city, country) in enumerate(companies):
        domain_clean = _clean_domain(domain)
        name_clean = _clean_name(name)

        wikidata = _query_wikidata(domain_clean, name_clean, country)

        geo = _query_osm(city, country)

        enriched.append(
            {
                "company_id": cid,
                "domain": domain,
                "domain_clean": domain_clean,
                "name_clean": name_clean,
                "wikidata_id": wikidata.get("wikidata_id", ""),
                "wikidata_industry": wikidata.get("industry", ""),
                "wikidata_hq_city": wikidata.get("hq_city", ""),
                "wikidata_country": wikidata.get("country", ""),
                "wikidata_employees": wikidata.get("employees", ""),
                "wikidata_match_method": wikidata.get("match_method", ""),
                "osm_city": geo.get("osm_city", ""),
                "osm_country": geo.get("osm_country", ""),
                "osm_lat": geo.get("osm_lat", ""),
                "osm_lon": geo.get("osm_lon", ""),
                "enriched_at": datetime.utcnow().isoformat(),
            }
        )

        if (i + 1) % 50 == 0:
            print(f"  Processed {i + 1}/{len(companies)}")

        if (i + 1) >= 100:
            print(f"  [DEMO] Stopping at 100 companies. Remove limit for full run.")
            break

    if enriched:
        execute_sql("DROP TABLE IF EXISTS company_enriched")
        cols = list(enriched[0].keys())
        create_sql = f"""
        CREATE TABLE company_enriched (
            {", ".join(f"{c} VARCHAR" for c in cols)}
        )
        """
        execute_sql(create_sql)

        with get_conn() as conn:
            for row in enriched:
                conn.execute(
                    f"INSERT INTO company_enriched ({','.join(cols)}) VALUES ({','.join(['?' for _ in cols])})",
                    list(row.values()),
                )

        print(f"  Enriched {len(enriched)} companies")
    else:
        print("  No companies enriched")


def run_etl():
    print("=" * 50)
    print("Company Enrichment: Wikidata + OSM")
    print("=" * 50)

    enrich_companies()

    print("=" * 50)
    print("Enrichment complete!")
    print("=" * 50)


if __name__ == "__main__":
    run_etl()
