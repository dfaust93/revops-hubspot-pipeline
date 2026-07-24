"""
Shared configuration — single source of truth for all constants.
Loaded once at import time; all ETL/analytics modules import from here.
"""

import os
import sys
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "..", ".env"))

HUBSPOT_API_URL = "https://api.hubapi.com"
HUBSPOT_ACCESS_TOKEN = os.environ.get("HUBSPOT_ACCESS_TOKEN", "")

# Warn (don't hard-fail) at import: read-only consumers (validate_data,
# revops.quality, the dashboard, tests) import this module but never call the
# HubSpot API, so a missing token must not crash them. The live ETL fetchers
# (etl/*.py) send the token in the auth header and fail loudly on the 401 if it
# is absent/invalid. Set HUBSPOT_ACCESS_TOKEN in .env locally or as the
# HUBSPOT_ACCESS_TOKEN repo secret in CI.
if not HUBSPOT_ACCESS_TOKEN:
    print(
        "WARNING: HUBSPOT_ACCESS_TOKEN not set — live ETL fetches will fail; "
        "DuckDB-only steps (validate, quality, dashboard) still work.",
        file=sys.stderr,
    )

# ── Pipeline stage definitions ─────────────────────────────────────────────
# Maps pipeline_name → {stage_id: stage_name}
# Includes all active stages (from HubSpot API) plus archived/deleted stage IDs
# found in historical deal data (marked with "(legacy)" suffix so they're
# distinguishable from live stages while still being resolvable).
PIPELINE_STAGES = {
    "Vantage PH": {
        "1094788154": "Meeting Setup",
        "1094788155": "Demo Presented",
        "1094788156": "Free Trial Stage",
        "1108219949": "NDA",
        "1096983877": "POC",
        "1094788158": "Proposal Stage",
        "1110283355": "Contract Sent",
        "1094788157": "On Hold - Revisit Later",
        "1106059850": "Stalled - Awaiting Direction",
        "1094788159": "Closed Won",
        "1094788160": "Closed Lost",
    },
    "Vantage PMF": {
        "1071783279": "Meeting Setup",
        "1071783280": "Demo Presented",
        "1071933517": "NDA",
        "1071783281": "Requirements Collected",
        "1071933518": "Proposal Stage",
        "1071783283": "POC",
        "1110110229": "Contract Sent",
        "1110110230": "On Hold - Revisit Later",
        "1110110231": "Stalled - Awaiting Direction",
        "1071783284": "Closed Won",
        "1071783285": "Closed Lost",
        # Archived stages found in historical data
        "1071933516": "Meeting Setup (legacy)",  # INITIAL stage, pre-dates current Meeting Setup
    },
    "pulse PH": {
        "1083296616": "Meeting Setup",
        "1083296617": "Demo Presented",
        "1110320242": "Questionnaire",
        "1083296618": "NDA",
        "1110110210": "POC",
        "1083296619": "Proposal Stage",
        "1083296620": "Contract Sent",
        "1083210340": "On Hold - Revisit Later",
        "1110304122": "Stalled - Awaiting Direction",
        "1083210339": "Closed Won",
        "1083296621": "Closed Lost",
    },
    "pulse TH": {
        "163639992": "Connected",
        "163533326": "Intro Completed",
        "163533329": "Requirement Gathered",
        "163533328": "Demo Completed",
        "2259089087": "Preliminary Quote Submitted",
        "163533330": "Proposal Submitted",
        "2259284714": "Contract",
        "163533331": "Closed won",
        "163533332": "Closed lost",
        "163639993": "Inactive",
        # Archived stages found in historical data
        "163551052": "Demo Scheduled (legacy)",  # Connected → [this] → Inactive
    },
    "Pulse ID": {
        "2411854576": "Connected",
        "2411854577": "Intro Completed",
        "2411854578": "Requirement Gathered",
        "2411854579": "Demo Completed",
        "2411854580": "Preliminary Quote Submitted",
        "2415850185": "Proposal Submitted",
        "2415850186": "Contract",
        "2415850187": "Closed won",
        "2415850188": "Closed lost",
        "2415850189": "Inactive",
    },
    "vantage TH": {
        "239270249": "Connected",
        "239270250": "Demo Completed",
        "239238749": "Trial/POC",
        "239256708": "Proposal Submitted",
        "239256710": "Contract",
        "239270254": "Closed Won",
        "239270255": "Closed Lost",
        "239256711": "Inactive",
        # Archived stages found in historical data
        "239256709": "Negotiation (legacy)",  # Proposal Submitted → [this] → Contract
        "239270251": "Demo Stage 1 (legacy)",  # Connected → [this] → Trial/POC
        "239270252": "Demo Stage 2 (legacy)",  # Connected → [this] → Trial/POC
        "239270253": "Demo Stage 3 (legacy)",  # → Trial/POC
        "266579305": "Post-Demo Follow Up (legacy)",  # Demo Completed → [this] → On Hold
        "947028613": "Contract Review (legacy)",  # Trial/POC → [this] → Closed Won
    },
    "Vantage ID": {
        "2413967057": "Connected",
        "2413967058": "Demo Completed",
        "2413967059": "Trial/POC",
        "2413967060": "Proposal Submitted",
        "2413967061": "Contract",
        "2413967062": "Closed Won",
        "2413967063": "Closed Lost",
        "2413967064": "Inactive",
    },
    "Other ID": {
        "2414796481": "Connected",
        "2414796482": "Intro Done",
        "2414796483": "Requirement Definition",
        "2411854570": "Proposal Submitted",
        "2414796484": "Commercials",
        "2414796485": "Contract",
        "2414796486": "Closed Won",
        "2414796487": "Closed Lost",
    },
    "Other TH": {
        "1079293856": "Appointment Scheduled",
        "1079293857": "Intro Done",
        "1079293858": "Requirement Definition",
        "1079293859": "Commercials",  # NB: was swapped in original config
        "1078979197": "Contract",
        "1079293861": "Closed Won",
        "1079293862": "Closed Lost",
    },
    "ScoreCard PH": {
        "1012905767": "Meeting Setup",
        "1012905768": "Demo Presented",
        "1012905769": "NDA",
        "1012905770": "POC",
        "1012905771": "Proposal Stage",
        "1110595174": "Contract Sent",
        "1110595175": "On Hold - Revisit Later",
        "1110595176": "Stalled - Awaiting Direction",
        "1012905772": "Closed Won",
        "1012905773": "Closed Lost",
    },
    "Brightline Analytics Pte. Ltd. Sales Pipeline": {
        "3546226": "Connected",
        "3546228": "Intro Completed",
        "168964418": "NDA",
        "3546238": "Requirement Definition",
        "70374235": "Receive Samples (mindox)",
        "70349457": "Free Trial",
        "168964419": "POC (mindox)",
        "3546229": "Proposal Submitted",
        "168964420": "Term Sheet",  # API returns "Term Sheet " (trailing space trimmed)
        "168964421": "Service Agreement",
        "3546231": "Closed won",
        "3546232": "Closed lost",
        "70332187": "Ghosted",
        # Archived stages found in historical data
        "3544481": "Pre-Close (legacy)",  # Requirement Definition → [this] → Closed won
        "3546227": "Pre-Connected (legacy)",  # INITIAL → [this] → Connected
        "3546230": "Contract Review (legacy)",  # [this] → Pre-Close / Closed lost
        "53496736": "Connected (sub-stage, legacy)",  # Connected → [this] → Connected
        "13154216": "Closed Lost (legacy)",  # pre-dates current pipeline structure
        "558178": "Contract Review 2 (legacy)",  # presentationscheduled → [this] → Proposal/Closed lost
        "51470963": "Contract (legacy)",  # in old looms cluster
        "51470964": "Negotiation (legacy)",  # Proposal Submitted → [this] → Contract (legacy)
        "51473327": "Connected (legacy)",
        "51473328": "Intro Requested (legacy)",
        "51473329": "Intro Completed (legacy)",
        "51473330": "Requirements (legacy)",
        "51473331": "Follow Up (legacy)",
        "51473332": "Proposal (legacy)",
        "51473333": "Closed Lost (legacy)",
        "53146245": "Sample Stage (legacy)",
    },
    "Testing Bant": {
        "2881696472": "SQL — Sales Qualified Lead",
        "2881696473": "Qualified To Buy",
        "2881696474": "Presentation Scheduled",
        "2881696475": "Decision Maker Bought-In",
        "2881696476": "Contract Sent",
        "2881696477": "Closed Won",
        "2881696478": "Closed Lost",
    },
}

# stage_id → pipeline_name (reverse lookup)
STAGE_TO_PIPELINE: dict[str, str] = {}
for _pipeline, _stages in PIPELINE_STAGES.items():
    for _sid in _stages:
        STAGE_TO_PIPELINE[_sid] = _pipeline

# Canonical stage order across all pipelines (lower = earlier in funnel)
STAGE_ORDER: dict[str, int] = {
    # Stage 1 — top of funnel / first contact
    "Meeting Setup": 1,
    "Intro Completed": 1,
    "Connected": 1,
    "Appointment Scheduled": 1,
    "SQL — Sales Qualified Lead": 1,
    # Stage 2 — early qualification
    "Demo Presented": 2,
    "Intro Done": 2,
    "Requirement Gathered": 2,
    "Demo Completed": 2,
    "Qualified To Buy": 2,
    "Presentation Scheduled": 2,
    # Stage 3 — requirements / discovery
    "Requirements Collected": 3,
    "Requirement Definition": 3,
    "Questionnaire": 3,
    "Preliminary Quote Submitted": 3,
    "Decision Maker Bought-In": 3,
    # Stage 4 — evaluation / trial
    "NDA": 4,
    "Trial/POC": 4,
    "Free Trial Stage": 4,
    "POC": 4,
    "POC (mindox)": 4,
    "Free Trial": 4,
    "Receive Samples (mindox)": 4,
    # Stage 5 — proposal / commercial
    "Proposal Stage": 5,
    "Proposal Submitted": 5,
    "Commercials": 5,
    "Term Sheet": 5,
    # Stage 6 — contract / close
    "Contract Sent": 6,
    "Contract": 6,
    "Service Agreement": 6,
    # Stage 7 — won
    "Closed Won": 7,
    "Closed won": 7,
    # Stage 8 — lost
    "Closed Lost": 8,
    "Closed lost": 8,
    # Stage 9–11 — stalled/hold/ghosted
    "On Hold - Revisit Later": 9,
    "Stalled - Awaiting Direction": 10,
    "Inactive": 10,
    "Ghosted": 11,
}

TERMINAL_STAGES = {"Closed Won", "Closed won", "Closed Lost", "Closed lost"}
STALLED_STAGES = {
    "On Hold - Revisit Later",
    "Stalled - Awaiting Direction",
    "Inactive",
    "Ghosted",
}
