"""
etl/stage_history.py — Backfill + incremental deal stage history from HubSpot.

Uses GET /crm/v3/objects/deals/{id}?propertiesWithHistory=dealstage,amount
to reconstruct every stage transition and its effective deal value.

Run order:
  - Backfill (--full): fetches all 500+ deals, ~55s at 0.1s sleep/call
  - Incremental (daily): only deals modified since last watermark
"""
import os
import sys
import time
import requests
from datetime import datetime, timezone
from typing import Optional

from core.config import HUBSPOT_API_URL, HUBSPOT_ACCESS_TOKEN
from core.db import bulk_upsert, get_watermark, set_watermark, truncate_and_insert

# Stage/pipeline resolution now comes from definitions/stages.yml (the live
# taxonomy incl. renamed/new pipelines) — same source etl/deals.py uses. The
# old core/config.py constants predated the portal restructure, which left
# history stage names desynced from deals.dealstage_name.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from revops.config import load_stages  # noqa: E402

_TAXONOMY = load_stages()

_HEADERS = {
    "Authorization": f"Bearer {HUBSPOT_ACCESS_TOKEN}",
    "Content-Type": "application/json",
}


def _resolve(stage_id: str):
    """Resolve a raw HubSpot stage id via the taxonomy.

    Returns (name, order, is_terminal). Stage ids are globally unique in
    stages.yml, so no pipeline scoping is needed. Falls back to
    (raw_id, None, False) for ids absent from the taxonomy — mirroring the old
    raw-id fallback and keeping the v1 'unknown order => FORWARD' direction rule.
    """
    if not stage_id:
        return stage_id, None, False
    hit = _TAXONOMY.stage_by_id(stage_id)
    if hit is None:
        return stage_id, None, False
    _pipeline, stage = hit
    return stage.name, stage.order, stage.is_terminal


def _get_deals_modified_since(since: Optional[datetime]) -> list[dict]:
    """Fetch all deal IDs (+ pipeline + dealname) modified since a date."""
    payload: dict = {
        "properties": [
            "pipeline", "dealstage", "hs_lastmodifieddate", "dealname",
            "deal_currency_code",
        ],
        "limit": 100,
    }
    if since:
        payload["filterGroups"] = [{"filters": [{
            "propertyName": "hs_lastmodifieddate",
            "operator": "GT",
            "value": int(since.timestamp() * 1000),
        }]}]

    deals, cursor = [], None
    while True:
        if cursor:
            payload["after"] = cursor

        resp = requests.post(
            f"{HUBSPOT_API_URL}/crm/v3/objects/deals/search",
            headers=_HEADERS, json=payload, timeout=30,
        )
        if resp.status_code != 200:
            print(f"  Error fetching deals: {resp.status_code}")
            break

        data = resp.json()
        deals.extend(data.get("results", []))
        paging = data.get("paging")
        cursor = paging.get("next", {}).get("after") if paging else None
        if not cursor:
            break
        time.sleep(0.1)

    return deals


def _get_deal_history(deal_id: str) -> dict[str, list[dict]] | None:
    """Fetch dealstage and amount property history for a single deal.

    Returns the propertiesWithHistory mapping on success, or None when the
    request failed (non-200) so callers can distinguish a fetch error from a
    deal that genuinely has no history.
    """
    resp = requests.get(
        f"{HUBSPOT_API_URL}/crm/v3/objects/deals/{deal_id}",
        headers=_HEADERS,
        params={"propertiesWithHistory": "dealstage,amount"},
        timeout=30,
    )
    if resp.status_code != 200:
        return None

    return resp.json().get("propertiesWithHistory", {})


def _amount_effective_at(amount_history: list[dict], at: datetime) -> float | None:
    """Latest valid amount revision at or before `at`; no current-value fallback."""
    if at.tzinfo is not None:
        at = at.astimezone(timezone.utc).replace(tzinfo=None)
    candidates = []
    for entry in amount_history or []:
        raw_ts = entry.get("timestamp")
        if not raw_ts:
            continue
        try:
            ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if ts.tzinfo is not None:
                ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
            value = float(entry.get("value"))
        except (TypeError, ValueError):
            continue
        if ts <= at:
            candidates.append((ts, value))
    return max(candidates, default=(None, None), key=lambda x: x[0] or at)[1]


def reconstruct_stage_history(
    deal_id: str,
    pipeline: str,
    hs_history: list[dict],
    amount_history: list[dict] | None = None,
    deal_currency: str | None = None,
) -> list[dict]:
    """
    Convert HubSpot's newest-first propertiesWithHistory list into
    an ordered list of stage residency rows ready for deal_stage_history.

    Each entry:
      {deal_id, pipeline, from_stage_id, from_stage_name, to_stage_id, to_stage_name,
       stage_order_from, stage_order_to, entered_at, exited_at, days_in_stage, direction, source_type}
    """
    if not hs_history:
        return []

    # Sort oldest → newest
    entries = sorted(hs_history, key=lambda e: e.get("timestamp", ""))

    rows = []

    for i, entry in enumerate(entries):
        to_stage_id = str(entry.get("value") or "")
        to_stage_name, to_order, to_is_terminal = _resolve(to_stage_id)

        entered_at_raw = entry.get("timestamp")
        if not entered_at_raw:
            continue
        try:
            entered_at = datetime.fromisoformat(entered_at_raw.replace("Z", "+00:00"))
            if entered_at.tzinfo is not None:
                entered_at = entered_at.astimezone(timezone.utc).replace(tzinfo=None)
        except Exception:
            continue

        # Determine exit time + days in stage
        if i + 1 < len(entries):
            next_raw = entries[i + 1].get("timestamp")
            try:
                exited_at = datetime.fromisoformat(next_raw.replace("Z", "+00:00"))
                if exited_at.tzinfo is not None:
                    exited_at = exited_at.astimezone(timezone.utc).replace(tzinfo=None)
                days_in_stage = (exited_at - entered_at).total_seconds() / 86400
            except Exception:
                exited_at = None
                days_in_stage = None
        else:
            exited_at = None
            days_in_stage = None

        # From stage (previous entry)
        if i == 0:
            from_stage_id = None
            from_stage_name = None
            stage_order_from = None
            direction = "INITIAL"
        else:
            prev_id = str(entries[i - 1].get("value") or "")
            from_stage_id = prev_id
            from_stage_name, stage_order_from, _ = _resolve(prev_id)

            if to_is_terminal:
                direction = "TERMINAL"
            elif stage_order_from is None or to_order is None:
                direction = "FORWARD"
            elif to_order > stage_order_from:
                direction = "FORWARD"
            elif to_order < stage_order_from:
                direction = "BACKWARD"
            else:
                direction = "STALLED"

        stage_order_to = to_order if to_order is not None else 99
        amount_at_change = _amount_effective_at(amount_history or [], entered_at)
        amount_at_change_usd = (
            amount_at_change
            if not deal_currency or deal_currency.strip().upper() == "USD"
            else None
        )

        rows.append({
            "deal_id": deal_id,
            "pipeline": pipeline,
            "from_stage_id": from_stage_id,
            "from_stage_name": from_stage_name,
            "to_stage_id": to_stage_id,
            "to_stage_name": to_stage_name,
            "stage_order_from": stage_order_from,
            "stage_order_to": stage_order_to,
            "entered_at": entered_at,
            "exited_at": exited_at,
            "days_in_stage": round(days_in_stage, 4) if days_in_stage is not None else None,
            "direction": direction,
            "source_type": "BACKFILL",
            "amount_at_change": amount_at_change,
            "amount_at_change_usd": amount_at_change_usd,
        })

    return rows


def run_etl(full_refresh: bool = False):
    print("\n=== Stage History ETL ===")
    watermark = get_watermark("stage_history")

    if full_refresh or not watermark:
        since = None
        print("Full backfill: fetching stage history for all deals...")
    else:
        since = watermark
        print(f"Incremental: processing deals modified since {watermark}...")

    deals = _get_deals_modified_since(since)
    print(f"  {len(deals)} deals to process")

    if not deals:
        print("  Nothing to do")
        set_watermark("stage_history")
        return 0

    all_rows = []
    errors = 0

    for idx, deal in enumerate(deals):
        deal_id = str(deal["id"])
        props = deal.get("properties", {})
        stage_id = str(props.get("dealstage") or "")
        resolved = _TAXONOMY.stage_by_id(stage_id)
        pipeline = resolved[0] if resolved else (props.get("pipeline") or "Unknown")
        dealname = props.get("dealname")

        histories = _get_deal_history(deal_id)
        if histories is None:
            errors += 1
            print(f"  WARN: stage history fetch failed for deal {deal_id} — skipping")
            continue
        rows = reconstruct_stage_history(
            deal_id,
            pipeline,
            histories.get("dealstage", []),
            histories.get("amount", []),
            props.get("deal_currency_code"),
        )
        for row in rows:
            row["dealname"] = dealname
        all_rows.extend(rows)

        if (idx + 1) % 50 == 0:
            print(f"  Processed {idx + 1}/{len(deals)} deals ({len(all_rows)} history rows so far)")

        time.sleep(0.1)

    if all_rows:
        if full_refresh and errors == 0:
            # Full refresh is an authoritative replacement. Besides removing
            # deleted source events, this repairs legacy rows whose timezone-aware
            # values were previously coerced into local wall-clock timestamps.
            count = truncate_and_insert("deal_stage_history", all_rows)
            print(f"Replaced with {count} stage history rows (0 errors)")
        else:
            # Incremental writes remain idempotent on the canonical UTC-naive key.
            count = bulk_upsert("deal_stage_history", all_rows, ["deal_id", "entered_at"])
            print(f"Upserted {count} stage history rows ({errors} errors)")
    else:
        print("No stage history rows generated")

    if errors == 0:
        set_watermark("stage_history")
    else:
        print(f"Watermark HELD ({errors} errors) — window will be retried next run")
    return len(all_rows)


if __name__ == "__main__":
    import sys
    run_etl(full_refresh="--full" in sys.argv)
