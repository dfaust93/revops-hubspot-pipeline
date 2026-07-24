"""
YAML definitions loader. Single entry point for everything under definitions/.
Validates at load time so a malformed definition fails the run immediately,
not three tables downstream.
"""

from pathlib import Path
from dataclasses import dataclass, field

import yaml

DEFINITIONS_DIR = Path(__file__).resolve().parents[2] / "definitions"

VALID_SEVERITIES = {"error", "warn", "info"}
VALID_SCOPES = {"open", "closed", "all"}
VALID_ENTITIES = {"deal", "company", "contact", "pipeline"}
VALID_STAGE_CLASSES = {"open", "won", "lost", "stalled"}

# Stage classification patterns for DQ engine (Phase 1 fallback)
OPEN_PATTERN = "dealstage_name NOT ILIKE '%won%' AND dealstage_name NOT ILIKE '%lost%'"
CLOSED_PATTERN = "(dealstage_name ILIKE '%won%' OR dealstage_name ILIKE '%lost%')"

# Archived stages with no inferable canonical order sort after everything live.
UNKNOWN_STAGE_ORDER = 99


@dataclass(frozen=True)
class Stage:
    id: str
    name: str
    order: int | None
    cls: str  # 'class' in YAML; renamed to avoid the Python keyword
    legacy: bool = False

    @property
    def effective_order(self) -> int:
        return self.order if self.order is not None else UNKNOWN_STAGE_ORDER

    @property
    def is_terminal(self) -> bool:
        return self.cls in ("won", "lost")


@dataclass(frozen=True)
class StageTaxonomy:
    canonical_orders: dict[int, str]
    pipelines: dict[str, list[Stage]]  # pipeline name → stages

    def all_stages(self) -> list[tuple[str, Stage]]:
        return [(p, s) for p, stages in self.pipelines.items() for s in stages]

    def stage_by_id(self, stage_id: str) -> tuple[str, Stage] | None:
        return self._by_id.get(stage_id)

    def __post_init__(self):
        object.__setattr__(
            self, "_by_id", {s.id: (p, s) for p, s in self.all_stages()}
        )


@dataclass(frozen=True)
class Pipeline:
    name: str
    hubspot_id: str
    display: str


@dataclass(frozen=True)
class PipelineTaxonomy:
    pipelines: list[Pipeline]              # live pipelines only
    consolidation: dict[str, str]          # deleted pipeline name → live target / 'Archived'

    @property
    def live_names(self) -> set[str]:
        return {p.name for p in self.pipelines}


@dataclass(frozen=True)
class QualityCheck:
    id: str
    entity: str
    scope: str
    severity: str
    description: str
    max_fail_pct: float
    enabled: bool = True
    gate: bool = False
    params: dict = field(default_factory=dict)


class DefinitionsError(ValueError):
    """A definitions YAML file is malformed."""


def _load_yaml(filename: str) -> dict:
    path = Path(DEFINITIONS_DIR) / filename
    with open(path) as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise DefinitionsError(f"{filename}: top level must be a mapping")
    return data


def load_pipelines(
    filename: str = "pipelines.yml", stages_file: str = "stages.yml"
) -> PipelineTaxonomy:
    data = _load_yaml(filename)
    raw = data.get("pipelines")
    if not raw:
        raise DefinitionsError(f"{filename}: no pipelines defined")

    pipelines, seen = [], set()
    for rp in raw:
        name = str(rp.get("name", "")).strip()
        hsid = str(rp.get("hubspot_id", "")).strip()
        if not name or not hsid:
            raise DefinitionsError(f"{filename}: pipeline needs name and hubspot_id: {rp}")
        if name in seen:
            raise DefinitionsError(f"{filename}: duplicate pipeline '{name}'")
        seen.add(name)
        pipelines.append(Pipeline(name=name, hubspot_id=hsid,
                                  display=str(rp.get("display", name)).strip()))

    # every live pipeline must exist in the stage taxonomy
    stage_pipelines = set(load_stages(stages_file).pipelines.keys())
    for p in pipelines:
        if p.name not in stage_pipelines:
            raise DefinitionsError(
                f"{filename}: live pipeline '{p.name}' not found in {stages_file}"
            )

    consolidation = data.get("consolidation") or {}
    valid_targets = seen | {"Archived"}
    for src, tgt in consolidation.items():
        if tgt not in valid_targets:
            raise DefinitionsError(
                f"{filename}: consolidation target '{tgt}' for '{src}' "
                f"is not a live pipeline or 'Archived'"
            )
    return PipelineTaxonomy(pipelines=pipelines, consolidation=dict(consolidation))


def load_quality_checks(filename: str = "quality_checks.yml") -> list[QualityCheck]:
    data = _load_yaml(filename)
    defaults = data.get("defaults", {})
    raw_checks = data.get("checks")
    if not raw_checks:
        raise DefinitionsError(f"{filename}: no checks defined")

    checks, seen_ids = [], set()
    for raw in raw_checks:
        cid = raw.get("id")
        if not cid:
            raise DefinitionsError(f"{filename}: check missing id: {raw}")
        if cid in seen_ids:
            raise DefinitionsError(f"{filename}: duplicate check id '{cid}'")
        seen_ids.add(cid)

        severity = raw.get("severity")
        if severity not in VALID_SEVERITIES:
            raise DefinitionsError(
                f"{filename}: check '{cid}' has invalid severity '{severity}'"
            )
        scope = raw.get("scope")
        if scope not in VALID_SCOPES:
            raise DefinitionsError(
                f"{filename}: check '{cid}' has invalid scope '{scope}'"
            )
        entity = raw.get("entity")
        if entity not in VALID_ENTITIES:
            raise DefinitionsError(
                f"{filename}: check '{cid}' has invalid entity '{entity}'"
            )

        threshold = raw.get("threshold") or {}
        max_fail_pct = threshold.get("max_fail_pct")
        if not isinstance(max_fail_pct, (int, float)) or max_fail_pct < 0:
            raise DefinitionsError(
                f"{filename}: check '{cid}' needs numeric threshold.max_fail_pct >= 0"
            )

        params = raw.get("params") or {}
        for key, value in params.items():
            if not isinstance(value, (int, float, str, bool)):
                raise DefinitionsError(
                    f"{filename}: check '{cid}' param '{key}' must be scalar"
                )

        checks.append(
            QualityCheck(
                id=cid,
                entity=entity,
                scope=scope,
                severity=severity,
                description=str(raw.get("description", "")).strip(),
                max_fail_pct=float(max_fail_pct),
                enabled=raw.get("enabled", defaults.get("enabled", True)),
                gate=raw.get("gate", defaults.get("gate", False)),
                params=params,
            )
        )
    return checks


def load_stages(filename: str = "stages.yml") -> StageTaxonomy:
    data = _load_yaml(filename)

    canonical_orders = data.get("canonical_orders")
    if not isinstance(canonical_orders, dict) or not canonical_orders:
        raise DefinitionsError(f"{filename}: canonical_orders missing or empty")
    for k in canonical_orders:
        if not isinstance(k, int):
            raise DefinitionsError(
                f"{filename}: canonical_orders key '{k}' must be an integer"
            )

    raw_pipelines = data.get("pipelines")
    if not raw_pipelines:
        raise DefinitionsError(f"{filename}: no pipelines defined")

    pipelines: dict[str, list[Stage]] = {}
    seen_ids: dict[str, str] = {}  # stage_id → pipeline (for dupe reporting)

    for raw_p in raw_pipelines:
        pname = raw_p.get("name")
        if not pname or not str(pname).strip():
            raise DefinitionsError(f"{filename}: pipeline with missing name")
        if pname in pipelines:
            raise DefinitionsError(f"{filename}: duplicate pipeline '{pname}'")

        raw_stages = raw_p.get("stages")
        if not raw_stages:
            raise DefinitionsError(f"{filename}: pipeline '{pname}' has no stages")

        stages = []
        for raw_s in raw_stages:
            sid = str(raw_s.get("id", "")).strip()
            sname = str(raw_s.get("name", "")).strip()
            if not sid:
                raise DefinitionsError(
                    f"{filename}: stage without id in pipeline '{pname}'"
                )
            if not sname:
                raise DefinitionsError(
                    f"{filename}: stage '{sid}' in '{pname}' has empty name"
                )
            if sid in seen_ids:
                raise DefinitionsError(
                    f"{filename}: stage id '{sid}' appears in both "
                    f"'{seen_ids[sid]}' and '{pname}' — ids must be globally unique"
                )
            seen_ids[sid] = pname

            cls = raw_s.get("class")
            if cls not in VALID_STAGE_CLASSES:
                raise DefinitionsError(
                    f"{filename}: stage '{sname}' ({sid}) has invalid class '{cls}'"
                )

            legacy = bool(raw_s.get("legacy", False))
            order = raw_s.get("order")
            if order is None:
                if not legacy:
                    raise DefinitionsError(
                        f"{filename}: live stage '{sname}' ({sid}) in '{pname}' "
                        f"must have a canonical order (only legacy stages may be null)"
                    )
            elif order not in canonical_orders:
                raise DefinitionsError(
                    f"{filename}: stage '{sname}' ({sid}) order {order} "
                    f"not in canonical_orders"
                )

            stages.append(Stage(id=sid, name=sname, order=order, cls=cls, legacy=legacy))

        live_classes = {s.cls for s in stages if not s.legacy}
        # all-legacy groups are deleted pipelines kept only for historical
        # resolvability — the won/lost requirement applies to live pipelines
        if live_classes and ("won" not in live_classes or "lost" not in live_classes):
            raise DefinitionsError(
                f"{filename}: pipeline '{pname}' must have live won and lost stages"
            )

        pipelines[pname] = stages

    return StageTaxonomy(canonical_orders=canonical_orders, pipelines=pipelines)


def load_fx_rates(filename: str = "fx_rates.yml") -> dict:
    """FX snapshot for currency normalization. Returns
    {"as_of": <str>, "rates": {CCY: units_per_usd}} with rates keyed by
    upper-cased currency code so lookups are case-insensitive. Rates must be
    positive numbers; USD (rate 1) is never listed and needs no conversion."""
    data = _load_yaml(filename)
    raw = data.get("rates") or {}
    if not isinstance(raw, dict):
        raise DefinitionsError(f"{filename}: 'rates' must be a mapping")

    rates: dict[str, float] = {}
    for ccy, rate in raw.items():
        code = str(ccy).strip().upper()
        if not code:
            raise DefinitionsError(f"{filename}: empty currency code")
        if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate <= 0:
            raise DefinitionsError(
                f"{filename}: rate for '{code}' must be a positive number, got {rate!r}"
            )
        if code == "USD":
            raise DefinitionsError(f"{filename}: USD must not be listed (it is the base)")
        rates[code] = float(rate)

    return {"as_of": data.get("as_of"), "rates": rates}
