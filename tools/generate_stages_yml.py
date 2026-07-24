"""
Migration tool: generate definitions/stages.yml by merging two sources.

1. HubSpot pipelines API (authoritative for live pipelines):
   - pipeline label/id, stage id/label
   - class from stage metadata: probability 1.0 + isClosed -> won,
     probability 0.0 + isClosed -> lost, stalled-type names -> stalled
2. core/config.py (historical stage ids no longer in the API):
   - config pipelines whose ids partially survive in a live pipeline are
     folded into that live pipeline as legacy stages (e.g. 'pulse TH' ids
     not carried over into the renamed 'Pulse')
   - config pipelines with no surviving ids become all-legacy groups under
     their original name (pipeline was deleted in HubSpot)
3. HubSpot default-pipeline string stage ids ('qualifiedtobuy', ...) seen in
   deal_stage_history — kept as an all-legacy group.

Requires HUBSPOT_ACCESS_TOKEN. Delete at Phase 3 cutover.
"""

import os
import re
import sys

import requests
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.config import (  # noqa: E402
    HUBSPOT_API_URL,
    HUBSPOT_ACCESS_TOKEN,
    PIPELINE_STAGES,
    STAGE_ORDER,
    STALLED_STAGES,
)

CANONICAL_ORDERS = {
    1: "first_contact",
    2: "early_qualification",
    3: "discovery",
    4: "evaluation",
    5: "proposal",
    6: "contract",
    7: "won",
    8: "lost",
    9: "on_hold",
    10: "stalled",
    11: "ghosted",
}

# Labels introduced by the portal restructure, not in v1 STAGE_ORDER
EXTRA_ORDERS = {
    "POC Service Agreement": 4,           # evaluation-phase agreement
    "Service Implementation Agreement": 6,
    "On Hold": 9,
}

STALLED_NAMES = {s.lower() for s in STALLED_STAGES} | {"on hold", "inactive", "ghosted"}

LEGACY_RE = re.compile(r"\s*\((?:[^)]*,\s*)?legacy\)\s*$")

# HubSpot default sales pipeline internal stage ids found in deal_stage_history
DEFAULT_PIPELINE_STAGES = [
    ("appointmentscheduled", "Appointment Scheduled (default)", 1, "open"),
    ("qualifiedtobuy", "Qualified To Buy (default)", 2, "open"),
    ("presentationscheduled", "Presentation Scheduled (default)", 2, "open"),
    ("decisionmakerboughtin", "Decision Maker Bought-In (default)", 3, "open"),
    ("contractsent", "Contract Sent (default)", 6, "open"),
    ("closedwon", "Closed Won (default)", 7, "won"),
    ("closedlost", "Closed Lost (default)", 8, "lost"),
]


def name_class(name: str) -> str:
    low = name.lower()
    if "won" in low:
        return "won"
    if "lost" in low:
        return "lost"
    if any(low.startswith(s) or s in low for s in STALLED_NAMES):
        return "stalled"
    return "open"


def api_class(label: str, probability, is_closed) -> str:
    if str(is_closed).lower() == "true":
        return "won" if float(probability) >= 1.0 else "lost"
    return "stalled" if name_class(label) == "stalled" else name_class(label)


def name_order(name: str, cls: str, is_legacy: bool):
    if name in STAGE_ORDER:
        return STAGE_ORDER[name]
    if name in EXTRA_ORDERS:
        return EXTRA_ORDERS[name]
    base = LEGACY_RE.sub("", name).strip()
    if base in STAGE_ORDER:
        return STAGE_ORDER[base]
    if cls == "won":
        return 7
    if cls == "lost":
        return 8
    if cls == "stalled":
        return 10
    return None if is_legacy else None


def fetch_live_pipelines() -> list[dict]:
    resp = requests.get(
        f"{HUBSPOT_API_URL}/crm/v3/pipelines/deals",
        headers={"Authorization": f"Bearer {HUBSPOT_ACCESS_TOKEN}"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["results"]


def main():
    live = fetch_live_pipelines()

    pipelines_out: list[dict] = []
    live_stage_ids: set[str] = set()
    # live pipeline label -> stage list (mutable, to append legacy strays)
    live_by_label: dict[str, list] = {}

    for p in sorted(live, key=lambda p: p["label"]):
        label = p["label"].strip()
        stages = []
        for s in sorted(p["stages"], key=lambda s: s["displayOrder"]):
            cls = api_class(
                s["label"], s["metadata"].get("probability"), s["metadata"].get("isClosed")
            )
            stages.append(
                {
                    "id": str(s["id"]),
                    "name": s["label"].strip(),
                    "order": name_order(s["label"].strip(), cls, False),
                    "class": cls,
                }
            )
            live_stage_ids.add(str(s["id"]))
        entry = {"name": label, "hubspot_id": str(p["id"]), "stages": stages}
        pipelines_out.append(entry)
        live_by_label[label] = stages

    # fold config.py stages not in the live API into the right group
    deleted_groups: list[dict] = []
    for cfg_pipeline, cfg_stages in PIPELINE_STAGES.items():
        survivors = [sid for sid in cfg_stages if sid in live_stage_ids]
        strays = {sid: nm for sid, nm in cfg_stages.items() if sid not in live_stage_ids}
        if not strays:
            continue

        stray_entries = []
        for sid, nm in strays.items():
            cls = name_class(nm)
            stray_entries.append(
                {
                    "id": sid,
                    "name": nm if LEGACY_RE.search(nm) else f"{nm} (legacy)",
                    "order": name_order(nm, cls, True),
                    "class": cls,
                    "legacy": True,
                }
            )

        if survivors:
            # renamed pipeline — attach strays to its live successor
            target_label = next(
                lbl for lbl, stages in live_by_label.items()
                if any(s["id"] in survivors for s in stages)
            )
            live_by_label[target_label].extend(stray_entries)
        else:
            deleted_groups.append(
                {"name": f"{cfg_pipeline} (deleted)", "stages": stray_entries}
            )

    # default sales pipeline ids seen in stage history
    deleted_groups.append(
        {
            "name": "Default Sales Pipeline (deleted)",
            "stages": [
                {"id": sid, "name": f"{nm} (legacy)", "order": order,
                 "class": cls, "legacy": True}
                for sid, nm, order, cls in DEFAULT_PIPELINE_STAGES
            ],
        }
    )

    doc = {
        "version": 2,
        "canonical_orders": CANONICAL_ORDERS,
        "pipelines": pipelines_out + deleted_groups,
    }

    path = os.path.join(ROOT, "definitions", "stages.yml")
    header = (
        "# Stage taxonomy — single source of truth for pipelines, stage ids,\n"
        "# canonical funnel order, and stage classification.\n"
        "# DRAFT until ratified with leadership.\n"
        "#\n"
        "# Live pipelines come from the HubSpot pipelines API (won/lost classes\n"
        "# from stage metadata). '(deleted)' groups hold stage ids that survive\n"
        "# only in historical deal data. legacy: true = archived stage id.\n"
        "#\n"
        "# class: open | won | lost | stalled\n"
        "# order: canonical cross-pipeline funnel position (see canonical_orders);\n"
        "#        null = archived stage with no inferable position (treated as 99)\n"
        "#\n"
        "# Generated by tools/generate_stages_yml.py (API + core/config.py merge).\n"
        "# Edit directly from now on — regenerate only if the portal changes.\n\n"
    )
    with open(path, "w") as f:
        f.write(header)
        yaml.dump(doc, f, sort_keys=False, allow_unicode=True, width=100)

    all_p = doc["pipelines"]
    n_stages = sum(len(p["stages"]) for p in all_p)
    n_legacy = sum(1 for p in all_p for s in p["stages"] if s.get("legacy"))
    print(f"Wrote {path}")
    print(f"  {len(pipelines_out)} live pipelines + {len(deleted_groups)} deleted groups, "
          f"{n_stages} stages ({n_legacy} legacy)")


if __name__ == "__main__":
    main()
