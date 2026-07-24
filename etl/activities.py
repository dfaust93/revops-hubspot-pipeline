"""
etl/activities.py — Incremental HubSpot activities ETL → DuckDB.
Uses search + deferred association backfill.
"""

import time
import requests
from datetime import date, datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from core.config import HUBSPOT_API_URL, HUBSPOT_ACCESS_TOKEN
from core.db import bulk_upsert, set_watermark, get_watermark, get_conn, execute_sql

ACTIVITY_TYPES = {
    "calls": {
        "properties": [
            "hs_timestamp",
            "hs_call_title",
            "hs_call_body",
            "hs_call_direction",
            "hs_call_status",
            "hs_call_to_number",
            "hs_activity_type",
            "hubspot_owner_id",
        ],
        "endpoint": "/crm/v3/objects/calls",
    },
    "emails": {
        "properties": [
            "hs_timestamp",
            "hs_email_subject",
            "hs_email_body",
            "hs_email_direction",
            "hs_email_status",
            "hubspot_owner_id",
        ],
        "endpoint": "/crm/v3/objects/emails",
    },
    "meetings": {
        "properties": [
            "hs_timestamp",
            "hs_meeting_title",
            "hs_meeting_body",
            "hs_meeting_start_time",
            "hs_meeting_end_time",
            "hs_meeting_location",
            "hs_meeting_outcome",
            "hs_activity_type",
            "hubspot_owner_id",
        ],
        "endpoint": "/crm/v3/objects/meetings",
    },
    "notes": {
        "properties": ["hs_timestamp", "hs_note_body", "hubspot_owner_id"],
        "endpoint": "/crm/v3/objects/notes",
    },
    "tasks": {
        "properties": [
            "hs_timestamp",
            "hs_task_subject",
            "hs_task_body",
            "hs_task_status",
            "hs_task_priority",
            "hs_task_type",
            "hs_task_reminder_date",
            "hubspot_owner_id",
        ],
        "endpoint": "/crm/v3/objects/tasks",
    },
}

_HEADERS = {
    "Authorization": f"Bearer {HUBSPOT_ACCESS_TOKEN}",
    "Content-Type": "application/json",
}

BACKFILL_DAYS = 365
SAFETY_WINDOW_MIN = 5
MAX_RETRIES = 4


def _request_with_backoff(
    method: str, url: str, **kwargs
) -> Optional[requests.Response]:
    delay = 2
    for attempt in range(1, MAX_RETRIES + 1):
        resp = requests.request(method, url, **kwargs)
        if resp.status_code == 429:
            time.sleep(delay)
            delay *= 2
            continue
        if resp.status_code >= 500 and attempt < MAX_RETRIES:
            time.sleep(delay)
            delay *= 2
            continue
        return resp
    return None


def _fetch_page(
    activity_type: str,
    props: list,
    after_cursor: Optional[str],
    start_date: Optional[datetime],
    filter_property: str = "hs_lastmodifieddate",
    end_date: Optional[datetime] = None,
) -> tuple:
    payload: dict = {
        "properties": props,
        "limit": 100,
    }
    if after_cursor:
        payload["after"] = after_cursor
    if start_date:
        filters = [{
            "propertyName": filter_property,
            "operator": "GTE",
            "value": int(start_date.timestamp() * 1000),
        }]
        if end_date:
            filters.append({
                "propertyName": filter_property,
                "operator": "LT",
                "value": int(end_date.timestamp() * 1000),
            })
        payload["filterGroups"] = [{"filters": filters}]

    url = f"{HUBSPOT_API_URL}/crm/v3/objects/{activity_type}/search"
    resp = _request_with_backoff(
        "POST", url, headers=_HEADERS, json=payload, timeout=45
    )
    if resp is None:
        raise RuntimeError(f"HubSpot {activity_type} request failed after retries")
    if resp.status_code != 200:
        raise RuntimeError(
            f"HubSpot {activity_type} search failed: HTTP {resp.status_code} "
            f"{resp.text[:300]}"
        )

    data = resp.json()
    paging = data.get("paging")
    cursor = paging.get("next", {}).get("after") if paging else None
    return data.get("results", []), cursor


def _association_rows(payload: dict, from_type: str, to_type: str) -> list[dict]:
    """Flatten every association target and label returned by a v4 batch read."""
    rows = []
    object_type = {"deals": "deal", "contacts": "contact", "companies": "company"}.get(
        to_type, to_type.removesuffix("s")
    )
    for item in payload.get("results", []):
        from_id = str(item.get("from", {}).get("id", ""))
        if not from_id:
            continue
        for target in item.get("to", []):
            object_id = str(target.get("toObjectId") or target.get("id") or "")
            if not object_id:
                continue
            association_types = target.get("associationTypes") or [{}]
            for association in association_types:
                label = association.get("label")
                rows.append({
                    "activity_type": from_type,
                    "activity_id": from_id,
                    "object_type": object_type,
                    "object_id": object_id,
                    "association_category": association.get("category"),
                    # -1 gives unlabeled responses a stable conflict key.
                    "association_type_id": association.get("typeId", -1),
                    "association_label": label,
                    "is_primary": str(label or "").strip().lower() == "primary",
                    "ingested_at": datetime.now(timezone.utc),
                })
    return rows


def _association_next_inputs(payload: dict) -> list[dict]:
    """Return per-source continuation cursors from a v4 batch response."""
    inputs = []
    for item in payload.get("results", []):
        from_id = item.get("from", {}).get("id")
        after = item.get("paging", {}).get("next", {}).get("after")
        if from_id and after:
            inputs.append({"id": str(from_id), "after": str(after)})
    return inputs


def fetch_associations_batch_all(
    activity_ids: list, from_type: str, to_type: str
) -> tuple[list[dict], dict[str, str], bool]:
    """Fetch all targets/labels, following per-source association pagination."""
    url = f"{HUBSPOT_API_URL}/crm/v4/associations/{from_type}/{to_type}/batch/read"
    all_rows: list[dict] = []
    first_map: dict[str, str] = {}

    for i in range(0, len(activity_ids), 100):
        batch = [str(aid) for aid in activity_ids[i : i + 100]]
        pending_inputs = [{"id": bid} for bid in batch]
        while pending_inputs:
            resp = _request_with_backoff(
                "POST", url, headers=_HEADERS,
                json={"inputs": pending_inputs}, timeout=60,
            )
            if resp is None or resp.status_code not in (200, 207):
                status = "request failed" if resp is None else f"HTTP {resp.status_code}"
                print(
                    f"  Warning: {from_type}->{to_type} batch {i // 100 + 1}: {status}"
                )
                return all_rows, first_map, False

            response_payload = resp.json()
            page_rows = _association_rows(response_payload, from_type, to_type)
            all_rows.extend(page_rows)
            for row in page_rows:
                first_map.setdefault(row["activity_id"], row["object_id"])
            pending_inputs = _association_next_inputs(response_payload)
            time.sleep(0.12)

    return all_rows, first_map, True


def fetch_associations_batch(activity_ids: list, from_type: str, to_type: str) -> dict:
    """Compatibility helper returning the first target while the bridge keeps all."""
    _rows, first_map, _success = fetch_associations_batch_all(
        activity_ids, from_type, to_type
    )
    return first_map


def _transform(activity: dict, activity_type: str) -> dict:
    props = activity.get("properties", {})

    def _ts(val):
        if not val:
            return None
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            return None

    activity_id = str(activity["id"])
    return {
        "id": activity_id,
        "activity_type": activity_type,
        # Object creation time answers "logged/booked this week". hs_timestamp
        # remains the scheduled/event time and may be in the future.
        "activity_created_at": _ts(activity.get("createdAt")),
        "activity_updated_at": _ts(activity.get("updatedAt")),
        "archived": bool(activity.get("archived", False)),
        "hs_timestamp": _ts(props.get("hs_timestamp")),
        "subject": (
            props.get("hs_call_title")
            or props.get("hs_email_subject")
            or props.get("hs_meeting_title")
            or props.get("hs_task_subject")
            or "Untitled"
        ),
        "body": (
            props.get("hs_call_body")
            or props.get("hs_email_body")
            or props.get("hs_meeting_body")
            or props.get("hs_task_body")
            or props.get("hs_note_body")
        ),
        "direction": props.get("hs_call_direction") or props.get("hs_email_direction"),
        "status": props.get("hs_call_status")
        or props.get("hs_email_status")
        or props.get("hs_task_status"),
        "outcome": props.get("hs_meeting_outcome"),
        "location": props.get("hs_meeting_location"),
        "meeting_start": _ts(props.get("hs_meeting_start_time")),
        "meeting_end": _ts(props.get("hs_meeting_end_time")),
        "call_to_number": props.get("hs_call_to_number"),
        "task_priority": props.get("hs_task_priority"),
        "task_type": props.get("hs_task_type"),
        "task_due_date": _ts(props.get("hs_task_reminder_date")),
        "hubspot_owner_id": props.get("hubspot_owner_id"),
        "deal_id": None,  # populated via deferred association backfill
        "contact_id": None,
        "company_id": None,
        "ingested_at": datetime.now(timezone.utc),
    }


def _event_time(row: dict) -> Optional[datetime]:
    """Activity business/event time — meeting_start for meetings, else
    hs_timestamp. Mirrors ACTIVITY_FACT.event_at in analytics/pipeline.py."""
    if row["activity_type"] == "meetings" and row.get("meeting_start"):
        return row["meeting_start"]
    return row.get("hs_timestamp")


def _drop_future_activities(
    rows: list[dict], today: Optional[date] = None
) -> tuple[list[dict], int]:
    """Split transformed rows into (kept, dropped_count), dropping any whose
    event date is *ahead of today*.

    HubSpot lets meetings/activities be booked into the future, so meeting_start
    / hs_timestamp can be a future timestamp — those rows pollute "activity
    happened" reporting and must never land in the DB. Compared on date
    granularity so an event later *today* is kept; only strictly-future days
    drop. Rows with no event time are kept (cannot classify)."""
    if today is None:
        today = datetime.now(timezone.utc).date()
    kept, dropped = [], 0
    for row in rows:
        et = _event_time(row)
        if et is not None and et.date() > today:
            dropped += 1
            continue
        kept.append(row)
    return kept, dropped


def run_activity_etl(activity_type: str, full_refresh: bool = False) -> int:
    print(f"\n  [{activity_type}]")
    props = list(dict.fromkeys(
        ACTIVITY_TYPES[activity_type]["properties"] + ["hs_lastmodifieddate"]
    ))

    watermark = None if full_refresh else get_watermark(f"activities_{activity_type}")
    if watermark:
        start_date = watermark - timedelta(minutes=SAFETY_WINDOW_MIN)
        filter_property = "hs_lastmodifieddate"
        print(f"    Incremental by last-modified time since {start_date}...")
    else:
        start_date = datetime.utcnow() - timedelta(days=BACKFILL_DAYS)
        # The one-time backfill is bounded by the business-event timestamp so it
        # includes the full reporting horizon without relying on when old records
        # were last edited. Subsequent runs switch to last-modified time.
        filter_property = "hs_timestamp"
        print(f"    Event-time backfill last {BACKFILL_DAYS} days since {start_date.date()}...")

    # HubSpot CRM search stops at 10,000 results per query. Full backfills are
    # partitioned into non-overlapping calendar-month windows so high-volume
    # types (notably email) remain complete.
    windows: list[tuple[datetime, Optional[datetime]]] = []
    if watermark:
        windows.append((start_date, None))
    else:
        window_start = start_date
        now = datetime.utcnow()
        while True:
            next_month = (
                datetime(window_start.year + 1, 1, 1)
                if window_start.month == 12
                else datetime(window_start.year, window_start.month + 1, 1)
            )
            if next_month > now:
                windows.append((window_start, None))
                break
            windows.append((window_start, next_month))
            window_start = next_month

    raw_by_id: dict[str, dict] = {}
    page = 0
    for window_start, window_end in windows:
        cursor = None
        while True:
            results, cursor = _fetch_page(
                activity_type, props, cursor, window_start, filter_property, window_end
            )
            if not results:
                break
            raw_by_id.update({str(result["id"]): result for result in results})
            page += 1
            print(f"    Page {page}: {len(results)} {activity_type}")
            if not cursor:
                break
            time.sleep(0.1)

    raw = list(raw_by_id.values())

    if not raw:
        print(f"    No {activity_type} found")
        return 0

    rows = []
    for r in raw:
        row = _transform(r, activity_type)
        rows.append(row)

    # Safeguard: never ingest activities whose event date is ahead of today.
    today = datetime.now(timezone.utc).date()
    rows, dropped = _drop_future_activities(rows, today)
    if dropped:
        print(f"    Skipped {dropped} future-dated {activity_type} (event date > {today})")

    if not rows:
        print(f"    No {activity_type} to upsert after future-date filter")
        set_watermark(f"activities_{activity_type}")
        return 0

    count = bulk_upsert("activities", rows, "id")
    print(f"    Upserted {count} {activity_type}")

    _enqueue_pending_associations([r["id"] for r in rows], activity_type)
    set_watermark(f"activities_{activity_type}")
    return count


def _enqueue_pending_associations(activity_ids: list, activity_type: str) -> None:
    if not activity_ids:
        return
    rows = [
        {
            "activity_id": str(aid),
            "activity_type": activity_type,
            "created_at": datetime.utcnow(),
        }
        for aid in activity_ids
    ]
    bulk_upsert("pending_activity_associations", rows, ["activity_id", "activity_type"])


def run_association_backfill(activity_type: Optional[str] = None) -> int:
    print("\n  [associations]")
    if activity_type:
        rows = execute_sql(
            """
            SELECT activity_id, activity_type
            FROM pending_activity_associations
            WHERE activity_type = ?
            """,
            (activity_type,),
            fetch=True,
        )
    else:
        rows = execute_sql(
            "SELECT activity_id, activity_type FROM pending_activity_associations",
            fetch=True,
        )

    if not rows:
        print("    No pending associations")
        return 0

    grouped: dict[str, list[str]] = {}
    for activity_id, a_type in rows:
        grouped.setdefault(a_type, []).append(str(activity_id))

    total_updated = 0
    with get_conn() as con:
        for a_type, ids in grouped.items():
            print(f"    {a_type}: {len(ids)} pending")
            for i in range(0, len(ids), 100):
                chunk = ids[i : i + 100]
                with ThreadPoolExecutor(max_workers=3) as pool:
                    deal_future = pool.submit(
                        fetch_associations_batch_all, chunk, a_type, "deals"
                    )
                    contact_future = pool.submit(
                        fetch_associations_batch_all, chunk, a_type, "contacts"
                    )
                    company_future = pool.submit(
                        fetch_associations_batch_all, chunk, a_type, "companies"
                    )

                deal_rows, deal_assoc, deal_ok = deal_future.result()
                contact_rows, contact_assoc, contact_ok = contact_future.result()
                company_rows, company_assoc, company_ok = company_future.result()

                # Do not replace known associations or clear the retry queue when
                # any object-type request failed. A later run can safely retry.
                if not (deal_ok and contact_ok and company_ok):
                    continue

                id_placeholders = ", ".join("?" for _ in chunk)
                for object_type, association_rows in (
                    ("deal", deal_rows),
                    ("contact", contact_rows),
                    ("company", company_rows),
                ):
                    con.execute(
                        f"""
                        DELETE FROM activity_associations
                        WHERE activity_type = ? AND object_type = ?
                          AND activity_id IN ({id_placeholders})
                        """,
                        [a_type, object_type, *chunk],
                    )
                    if association_rows:
                        con.executemany(
                            """
                            INSERT INTO activity_associations (
                                activity_type, activity_id, object_type, object_id,
                                association_category, association_type_id,
                                association_label, is_primary, ingested_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT (
                                activity_type, activity_id, object_type, object_id,
                                association_type_id
                            ) DO UPDATE SET
                                association_category = EXCLUDED.association_category,
                                association_label = EXCLUDED.association_label,
                                is_primary = EXCLUDED.is_primary,
                                ingested_at = EXCLUDED.ingested_at
                            """,
                            [tuple(row.values()) for row in association_rows],
                        )

                updates = []
                for aid in chunk:
                    updates.append(
                        (
                            deal_assoc.get(aid),
                            contact_assoc.get(aid),
                            company_assoc.get(aid),
                            aid,
                        )
                    )

                update_values = ", ".join("(?, ?, ?, ?)" for _ in updates)
                update_params = [value for row in updates for value in row]
                con.execute(
                    f"""
                    WITH updates(deal_id, contact_id, company_id, activity_id) AS (
                        VALUES {update_values}
                    )
                    UPDATE activities AS a
                    SET deal_id = u.deal_id,
                        contact_id = u.contact_id,
                        company_id = u.company_id
                    FROM updates u
                    WHERE a.id = u.activity_id AND a.activity_type = ?
                    """,
                    [*update_params, a_type],
                )
                total_updated += len(updates)

                con.execute(
                    f"""
                    DELETE FROM pending_activity_associations
                    WHERE activity_type = ? AND activity_id IN ({id_placeholders})
                    """,
                    [a_type, *chunk],
                )

    print(f"    Association updates applied: {total_updated}")
    return total_updated


def build_activity_deal_attribution() -> int:
    """Choose one conservative deal attribution per activity.

    Direct associations are accepted only when there is exactly one deal. When
    there is no direct deal, a company/contact-company path is accepted only if
    it resolves to exactly one deal. Ambiguous activities stay visible but are
    deliberately not assigned to an arbitrary deal.
    """
    execute_sql("TRUNCATE TABLE activity_deal_attribution")
    execute_sql(
        """
        INSERT INTO activity_deal_attribution
        WITH direct_candidates AS (
            SELECT activity_type, activity_id, object_id AS deal_id
            FROM activity_associations
            WHERE object_type = 'deal'
            UNION
            SELECT activity_type, id, deal_id
            FROM activities a
            WHERE deal_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM activity_associations aa
                  WHERE aa.activity_type = a.activity_type
                    AND aa.activity_id = a.id AND aa.object_type = 'deal'
              )
        ),
        direct_rollup AS (
            SELECT activity_type, activity_id, COUNT(DISTINCT deal_id) AS n,
                   MIN(deal_id) AS deal_id
            FROM direct_candidates
            GROUP BY activity_type, activity_id
        ),
        company_sources AS (
            SELECT activity_type, activity_id, object_id AS company_id,
                   'COMPANY_SINGLE' AS source_method
            FROM activity_associations
            WHERE object_type IN ('company', 'companie')
            UNION
            SELECT activity_type, id, company_id, 'COMPANY_SINGLE'
            FROM activities WHERE company_id IS NOT NULL
            UNION
            SELECT aa.activity_type, aa.activity_id, c.company_id,
                   'CONTACT_COMPANY_SINGLE'
            FROM activity_associations aa
            JOIN contacts c ON c.id = aa.object_id
            WHERE aa.object_type = 'contact' AND c.company_id IS NOT NULL
        ),
        company_candidates AS (
            SELECT DISTINCT cs.activity_type, cs.activity_id, d.id AS deal_id,
                   cs.source_method
            FROM company_sources cs
            JOIN deals d ON d.company_id = cs.company_id
        ),
        company_rollup AS (
            SELECT activity_type, activity_id, COUNT(DISTINCT deal_id) AS n,
                   MIN(deal_id) AS deal_id, MIN(source_method) AS source_method
            FROM company_candidates
            GROUP BY activity_type, activity_id
        )
        SELECT
            a.activity_type,
            a.id,
            CASE
                WHEN dr.n = 1 THEN dr.deal_id
                WHEN COALESCE(dr.n, 0) = 0 AND cr.n = 1 THEN cr.deal_id
            END AS deal_id,
            CASE
                WHEN dr.n = 1 THEN 'DIRECT'
                WHEN dr.n > 1 THEN 'AMBIGUOUS_DIRECT'
                WHEN cr.n = 1 THEN cr.source_method
                WHEN cr.n > 1 THEN 'AMBIGUOUS_COMPANY'
                ELSE 'UNLINKED'
            END AS attribution_method,
            CASE
                WHEN dr.n = 1 THEN 'HIGH'
                WHEN COALESCE(dr.n, 0) = 0 AND cr.n = 1 THEN 'MEDIUM'
                ELSE 'NONE'
            END AS attribution_confidence,
            CASE WHEN COALESCE(dr.n, 0) > 0 THEN dr.n ELSE COALESCE(cr.n, 0) END,
            NOW()
        FROM activities a
        LEFT JOIN direct_rollup dr
          ON dr.activity_type = a.activity_type AND dr.activity_id = a.id
        LEFT JOIN company_rollup cr
          ON cr.activity_type = a.activity_type AND cr.activity_id = a.id
        """
    )
    rows = execute_sql("SELECT COUNT(*) FROM activity_deal_attribution", fetch=True)
    count = rows[0][0] if rows else 0
    print(f"    Activity deal attribution: {count} activities classified")
    return count


def run_etl(full_refresh: bool = False, activity_type: Optional[str] = None):
    print("\n=== Activities ETL ===")
    total = 0
    types = [activity_type] if activity_type else list(ACTIVITY_TYPES)
    for a_type in types:
        total += run_activity_etl(a_type, full_refresh)
    print(f"Activities total: {total}")
    run_association_backfill(activity_type=activity_type)
    return total


if __name__ == "__main__":
    import sys

    activity_type = None
    if "--type" in sys.argv:
        idx = sys.argv.index("--type")
        if idx + 1 < len(sys.argv):
            activity_type = sys.argv[idx + 1]
    run_etl(full_refresh="--full" in sys.argv, activity_type=activity_type)
