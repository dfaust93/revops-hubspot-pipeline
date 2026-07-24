"""Governed current deal geography derived from company associations.

Country is a property of the currently associated company, not a historical
deal property.  This stage creates a one-row-per-deal dimension so downstream
reporting does not repeat (or subtly disagree on) association fallback logic.
"""

from core.db import execute_sql


def run_etl():
    print("\n=== Deal Geography ===")

    execute_sql(
        """
        CREATE OR REPLACE TABLE dim_deal_geography AS
        WITH activity_company_candidates AS (
            SELECT
                deal_id,
                COUNT(DISTINCT company_id) AS candidate_company_count,
                MIN(company_id) AS sole_company_id
            FROM activities
            WHERE deal_id IS NOT NULL AND company_id IS NOT NULL
            GROUP BY deal_id
        ),
        resolved AS (
            SELECT
                d.id AS deal_id,
                CASE
                    WHEN d.company_id IS NOT NULL THEN d.company_id
                    WHEN ac.candidate_company_count = 1 THEN ac.sole_company_id
                END AS company_id,
                CASE
                    WHEN d.company_id IS NOT NULL THEN 'Current deal company'
                    WHEN ac.candidate_company_count = 1 THEN 'Unique activity company'
                    ELSE 'Unavailable'
                END AS geography_basis,
                COALESCE(ac.candidate_company_count, 0) AS candidate_company_count,
                d.company_id IS NOT NULL AS has_direct_company
            FROM deals d
            LEFT JOIN activity_company_candidates ac ON ac.deal_id = d.id
        ),
        sourced AS (
            SELECT
                r.*,
                c.id IS NOT NULL AS company_record_found,
                NULLIF(TRIM(c.country), '') AS country_raw
            FROM resolved r
            LEFT JOIN companies c ON c.id = r.company_id
        )
        SELECT
            deal_id,
            company_id,
            country_raw,
            CASE LOWER(country_raw)
                WHEN 'viet nam' THEN 'Vietnam'
                WHEN 'vietnam' THEN 'Vietnam'
                WHEN 'us' THEN 'United States'
                WHEN 'u.s.' THEN 'United States'
                WHEN 'usa' THEN 'United States'
                WHEN 'u.s.a.' THEN 'United States'
                WHEN 'united states of america' THEN 'United States'
                WHEN 'united states' THEN 'United States'
                WHEN 'uk' THEN 'United Kingdom'
                WHEN 'u.k.' THEN 'United Kingdom'
                WHEN 'great britain' THEN 'United Kingdom'
                WHEN 'united kingdom' THEN 'United Kingdom'
                ELSE COALESCE(country_raw, 'Unknown')
            END AS country,
            geography_basis,
            CASE
                WHEN has_direct_company AND NOT company_record_found
                    THEN 'Company record missing'
                WHEN NOT has_direct_company AND candidate_company_count > 1
                    THEN 'Ambiguous activity companies'
                WHEN company_id IS NULL THEN 'No company association'
                WHEN country_raw IS NULL THEN 'Company country missing'
                WHEN geography_basis = 'Unique activity company'
                    THEN 'Known - activity inferred'
                ELSE 'Known - direct association'
            END AS geography_status,
            candidate_company_count,
            NOW() AS computed_at
        FROM sourced
        """
    )

    execute_sql(
        """
        CREATE OR REPLACE TABLE rpt_deal_geography_coverage AS
        SELECT
            COUNT(*) AS total_deals,
            COUNT(*) FILTER (WHERE geography_status = 'Known - direct association')
                AS known_direct_deals,
            COUNT(*) FILTER (WHERE geography_status = 'Known - activity inferred')
                AS known_activity_inferred_deals,
            COUNT(*) FILTER (WHERE geography_status LIKE 'Known%') AS known_country_deals,
            COUNT(*) FILTER (WHERE geography_status = 'Company country missing')
                AS missing_country_deals,
            COUNT(*) FILTER (WHERE geography_status = 'No company association')
                AS no_company_deals,
            COUNT(*) FILTER (WHERE geography_status = 'Ambiguous activity companies')
                AS ambiguous_company_deals,
            COUNT(*) FILTER (WHERE geography_status = 'Company record missing')
                AS missing_company_record_deals,
            COUNT(*) FILTER (WHERE country = 'Unknown') AS unknown_country_deals,
            COALESCE(
                ROUND(100.0 * COUNT(*) FILTER (WHERE geography_status LIKE 'Known%')
                      / NULLIF(COUNT(*), 0), 1),
                0
            ) AS country_coverage_pct,
            NOW() AS computed_at
        FROM dim_deal_geography
        """
    )

    rows = execute_sql(
        """SELECT total_deals, known_country_deals, unknown_country_deals,
                  country_coverage_pct
           FROM rpt_deal_geography_coverage""",
        fetch=True,
    )
    total, known, unknown, coverage = rows[0] if rows else (0, 0, 0, 0)
    print(
        f"  dim_deal_geography: {total} deals "
        f"({known} known, {unknown} unknown, {coverage}% coverage)"
    )
    return total


if __name__ == "__main__":
    run_etl()
