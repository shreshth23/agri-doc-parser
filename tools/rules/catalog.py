"""
The catalogue: every source, variety attribute, signal and rule that applies to
ONE crop, loaded from JSON and cross-checked.

Rules and signals differ from crop to crop (a signal that reads `s5_*` means
"flowering" only because rice's crop config calls stage 5 Flowering), so the
JSON lives in two scopes:

    common/                 applies to every crop
        sources/ attributes/ signals/ definitions/
    crops/<crop>/           applies to that crop only (<crop> = the crop
        sources/ attributes/ signals/ definitions/      config's "crop", e.g. rice)

A crop's catalogue is common/ + crops/<crop>/. The same id may exist under two
different crops (they are separate catalogues); the same id in common/ and in
a crop is an error rather than a silent override.

A rule names signals, a signal names variables, a variable comes from a source,
and a rule names variety attributes. Any broken link is a RuleError at load
time, naming the file — so a typo fails when the server starts, not as a
silently "not applicable" rule later.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .engine import (RULES_DIR, RuleError, expr_vars, load_definitions, validate_attribute,
                     validate_card, validate_rule, validate_signal)
from .loaders import Source, load_sources

COMMON = "common"
CROPS_DIR = "crops"
FOLDERS = ("sources", "attributes", "signals", "definitions", "evidence")
REGISTRY_FILE = "variables.json"


class Catalog:
    def __init__(self, sources: dict[str, Source], attributes: dict[str, dict], signals: dict[str, dict],
                 rules: dict[str, dict], *, crop: Optional[str] = None, files: Optional[dict] = None,
                 scopes: Optional[dict] = None, cards: Optional[dict] = None, registry: Optional[set] = None,
                 farmer_vars: Optional[dict] = None):
        self.crop = crop
        self.sources = sources
        self.attributes = attributes
        self.signals = signals
        self.rules = rules
        self.cards = cards or {}
        self.registry = registry     # variable ids from the crop's variables.json; None when it has none
        self.farmer_vars = farmer_vars  # farmer-answer ids (group C) -> allowed values; None without variables.json
        self.files = files or {}     # {folder: {id: "crops/rice/signals/x.json"}}
        self.scopes = scopes or {}   # {folder: {id: "common" | "<crop>"}}
        self._variable_index: dict = {}

    def _where(self, folder: str, item_id: str) -> str:
        return self.files.get(folder, {}).get(item_id, f"{folder}/{item_id}.json")

    def scope_of(self, folder: str, item_id: str) -> str:
        """'common' or the crop a definition belongs to."""
        return self.scopes.get(folder, {}).get(item_id, COMMON)

    # ── variables ────────────────────────────────────────────────────────────

    def variable_index(self, config=None) -> dict[str, tuple[Source, dict]]:
        """{variable: (source, metadata)} for a crop config (None = any config of this crop)."""
        key = (config.crop, config.duration_class, config.season, config.total_days) if config is not None else None
        if key not in self._variable_index:
            index: dict[str, tuple[Source, dict]] = {}
            for source in self.sources.values():
                for name, meta in source.variables(config).items():
                    if name in index:
                        raise RuleError(f"{source.where}: variable {name!r} is already provided by source "
                                        f"{index[name][0].id!r} ({index[name][0].where})")
                    index[name] = (source, meta or {})
            self._variable_index[key] = index
        return self._variable_index[key]

    def source_of(self, variable: str, config=None) -> Optional[Source]:
        entry = self.variable_index(config).get(variable)
        return entry[0] if entry else None

    def kind_of(self, variable: str, config=None) -> str:
        source = self.source_of(variable, config) or self.source_of(variable)
        return source.kind if source else "data"

    def describe_variables(self, config=None) -> list[dict]:
        """What /api/variables exposes."""
        return [
            {"variable": name, "source": source.id, "scope": self.scope_of("sources", source.id),
             "grain": source.grain, "kind": source.kind,
             "unit": meta.get("unit"), "stage": meta.get("stage"), "description": meta.get("description")}
            for name, (source, meta) in sorted(self.variable_index(config).items())
        ]

    def describe_signals(self) -> list[dict]:
        """What /api/signals exposes."""
        used_by: dict[str, list[str]] = {}
        for rule in self.rules.values():
            for use in rule.get("uses", []):
                used_by.setdefault(use["signal"], []).append(rule["id"])
        return [
            {"id": s["id"], "name": s.get("name", s["id"]), "description": s.get("description"),
             "scope": self.scope_of("signals", s["id"]),
             "side": s.get("side", "location"), "stage": s.get("stage"), "kind": s.get("kind"),
             "unit": s.get("unit"), "needs": s.get("needs") or s.get("attributes") or [],
             "args": s.get("args", {}), "evidence": s.get("evidence", []), "caveats": s.get("caveats", []),
             "used_by": sorted(set(used_by.get(s["id"], [])))}
            for s in self.signals.values()
        ]

    # ── cross-checks ─────────────────────────────────────────────────────────

    def validate(self) -> None:
        variables = self.variable_index()
        for source in self.sources.values():
            for name in source.variables():
                unknown = source.depends_on(name) - set(variables)
                if unknown:
                    raise RuleError(f"{source.where}: {name} reads variable(s) {sorted(unknown)} "
                                    f"that no source provides")

        for sid, signal in self.signals.items():
            where = self._where("signals", sid)
            if signal.get("side", "location") == "variety":
                unknown = set(signal["attributes"]) - set(self.attributes)
                if unknown:
                    raise RuleError(f"{where}: unknown attribute(s) {sorted(unknown)} — add them to attributes/")
            else:
                unknown = set(signal["needs"]) - set(variables)
                if unknown:
                    raise RuleError(f"{where}: needs variable(s) {sorted(unknown)} that no source provides")

        for rid, rule in self.rules.items():
            where = self._where("definitions", rid)
            scope = self.scope_of("definitions", rid)
            applies = [c.lower() for c in (rule.get("applies_to") or {}).get("crop", [])]
            if scope != COMMON and applies and scope not in applies:
                raise RuleError(f"{where}: lives under crops/{scope}/ but applies_to.crop is {applies}")
            unknown = set(rule.get("variety", [])) - set(self.attributes)
            if unknown:
                raise RuleError(f"{where}: unknown attribute(s) {sorted(unknown)} — add them to attributes/")
            for i, use in enumerate(rule.get("uses", [])):
                signal = self.signals.get(use["signal"])
                if signal is None:
                    raise RuleError(f"{where}: uses[{i}] names unknown signal {use['signal']!r}")
                declared = signal.get("args", {})
                extra = set(use.get("with", {})) - set(declared)
                if extra:
                    raise RuleError(f"{where}: uses[{i}] passes argument(s) {sorted(extra)} that signal "
                                    f"{signal['id']!r} does not take")
                unbound = [a for a, spec in declared.items()
                           if a not in use.get("with", {}) and not (isinstance(spec, dict) and "default" in spec)]
                if unbound:
                    raise RuleError(f"{where}: uses[{i}] must bind argument(s) {unbound} of signal {signal['id']!r}")
                if signal.get("side", "location") == "variety":
                    if use.get("on", "target") != "target":
                        raise RuleError(f"{where}: uses[{i}] sets 'on' for a variety signal")
                    missing = set(signal["attributes"]) - set(rule.get("variety", []))
                    if missing:
                        raise RuleError(f"{where}: signal {signal['id']!r} reads attribute(s) {sorted(missing)} — "
                                        f"list them under 'variety'")
            self._check_rule_names(rule, where)
            self._check_rule_card(rule, where)
            self._check_farm_context(rule, where)

    def _check_farm_context(self, rule: dict, where: str) -> None:
        """`farm` and `farm_context.skip_when` may only name farmer-answer
        variables (group C in variables.json), and skip_when only their allowed values."""
        if rule.get("farm"):
            if self.farmer_vars is None:
                raise RuleError(f"{where}: 'farm' needs the crop's {REGISTRY_FILE}")
            unknown = [v for v in rule["farm"] if v not in self.farmer_vars]
            if unknown:
                raise RuleError(f"{where}: 'farm' names {unknown}, which are not farmer answers in {REGISTRY_FILE}")
        skip_when = (rule.get("farm_context") or {}).get("skip_when") or {}
        if not skip_when:
            return
        if self.farmer_vars is None:
            raise RuleError(f"{where}: farm_context needs the crop's {REGISTRY_FILE}")
        for var, values in skip_when.items():
            if var not in self.farmer_vars:
                raise RuleError(f"{where}: farm_context names {var!r}, which is not a farmer answer in {REGISTRY_FILE}")
            allowed = self.farmer_vars[var]
            bad = [v for v in values if allowed and v not in allowed]
            if not isinstance(values, list) or not values or bad:
                raise RuleError(f"{where}: farm_context.skip_when.{var} must list values from {allowed}")

    def _check_rule_card(self, rule: dict, where: str) -> None:
        """A rule's card must exist and read only names the rule defines."""
        if not rule.get("card"):
            return
        card = self.cards.get(rule["card"])
        if card is None:
            raise RuleError(f"{where}: names unknown evidence card {rule['card']!r}")
        aliases = {use.get("as", use["signal"]) for use in rule.get("uses", [])}
        known = aliases | set(rule.get("variety", [])) | set(rule.get("farm", [])) | {"params", "context"} | \
            {d["name"] for d in rule.get("derived", [])}
        card_where = self._where("evidence", card["id"])
        for s in card["diagnostic_signals"]:
            if s["binding"] not in aliases:
                raise RuleError(f"{card_where}: signal {s['signal_id']} binds {s['binding']!r}, "
                                f"which rule {rule['id']!r} does not use")
            unknown = expr_vars(s["active_when"]) - known
            if unknown:
                raise RuleError(f"{card_where}: signal {s['signal_id']}.active_when uses unknown name(s) {sorted(unknown)}")
        if self.registry is not None:
            for q in card.get("missing_variable_questions", []):
                if q["missing_variable"] not in self.registry:
                    raise RuleError(f"{card_where}: question about {q['missing_variable']!r}, "
                                    f"which is not in {REGISTRY_FILE}")

    @staticmethod
    def _check_rule_names(rule: dict, where: str) -> None:
        """Every name an expression reads must be defined before it is read."""
        known = set(rule.get("variety", [])) | set(rule.get("farm", [])) | {"params", "context"}
        for i, d in enumerate(rule.get("derived", [])):
            unknown = expr_vars(d["expr"]) - known
            if unknown:
                raise RuleError(f"{where}: derived[{i}] uses unknown name(s) {sorted(unknown)}")
            known.add(d["name"])
        for i, use in enumerate(rule.get("uses", [])):
            for arg, expr in use.get("with", {}).items():
                unknown = expr_vars(expr) - known
                if unknown:
                    raise RuleError(f"{where}: uses[{i}].with.{arg} uses unknown name(s) {sorted(unknown)}")
            known.add(use.get("as", use["signal"]))
        unknown = expr_vars(rule["decision"]["when"]) - known
        if unknown:
            raise RuleError(f"{where}: decision.when uses unknown name(s) {sorted(unknown)}")

    def needed_variables(self, rules: list[dict]) -> set[str]:
        """Location variables the given rules will read."""
        out: set[str] = set()
        for rule in rules:
            for use in rule.get("uses", []):
                out.update(self.signals[use["signal"]].get("needs", []))
        return out

    def needs_source_frame(self, rules: list[dict]) -> bool:
        return any(use.get("on") == "source" for rule in rules for use in rule.get("uses", []))


def _crop_key(crop: Optional[str]) -> Optional[str]:
    return crop.strip().lower() if crop and crop.strip() else None


def available_crops(root: Path | str = RULES_DIR) -> list[str]:
    """Crops that have their own definitions under crops/."""
    base = Path(root) / CROPS_DIR
    if not base.is_dir():
        return []
    return sorted(d.name for d in base.iterdir() if d.is_dir() and any(d.glob("*/*.json")))


def load_catalog(root: Path | str = RULES_DIR, crop: Optional[str] = None) -> Catalog:
    """common/ + crops/<crop>/ under `root`, cross-checked. Without a crop (or
    for a crop with no folder yet) the catalogue is just what is in common/."""
    root = Path(root)
    crop = _crop_key(crop)
    scopes = [(COMMON, COMMON)]
    if crop and (root / CROPS_DIR / crop).is_dir():
        scopes.append((crop, f"{CROPS_DIR}/{crop}"))

    validators = {"attributes": (validate_attribute, "attribute"), "signals": (validate_signal, "signal"),
                  "definitions": (validate_rule, "rule"), "evidence": (validate_card, "evidence card")}
    merged: dict[str, dict] = {folder: {} for folder in FOLDERS}
    files: dict[str, dict] = {folder: {} for folder in FOLDERS}
    owner: dict[str, dict] = {folder: {} for folder in FOLDERS}

    def add(folder: str, scope: str, where: str, item_id: str, item) -> None:
        if item_id in merged[folder]:
            raise RuleError(f"{where}: id {item_id!r} is already defined in {files[folder][item_id]} — "
                            f"a crop cannot redefine something from common/; give it its own id")
        merged[folder][item_id] = item
        files[folder][item_id] = where
        owner[folder][item_id] = scope

    for scope, rel in scopes:
        for source in load_sources(root / rel / "sources", crop=crop, prefix=f"{rel}/sources").values():
            add("sources", scope, source.where, source.id, source)
        for folder, (validate, what) in validators.items():
            names: dict[str, str] = {}
            for item_id, item in load_definitions(root / rel / folder, validate, what, names).items():
                add(folder, scope, f"{rel}/{folder}/{names[item_id]}", item_id, item)

    for rule_id, rule in merged["definitions"].items():
        rule.setdefault("enabled", True)
        if owner["definitions"][rule_id] != COMMON:
            rule.setdefault("applies_to", {}).setdefault("crop", [owner["definitions"][rule_id]])

    registry = farmer_vars = None
    if crop and (root / CROPS_DIR / crop / REGISTRY_FILE).exists():
        reg = json.loads((root / CROPS_DIR / crop / REGISTRY_FILE).read_text(encoding="utf-8"))
        # A variable may name the engine attribute that reads it ("attribute"), so a card can ask about either id.
        registry = {v["id"] for v in reg["variables"]} | {v["attribute"] for v in reg["variables"] if v.get("attribute")}
        farmer_vars = {v["id"]: v.get("allowed") or [] for v in reg["variables"] if v.get("group") == "C"}
    catalog = Catalog(merged["sources"], merged["attributes"], merged["signals"], merged["definitions"],
                      crop=crop, files=files, scopes=owner, cards=merged["evidence"], registry=registry,
                      farmer_vars=farmer_vars)
    catalog.validate()
    return catalog


@lru_cache
def _cached_catalog(crop: Optional[str]) -> Catalog:
    return load_catalog(crop=crop)


def get_catalog(crop: Optional[str] = None) -> Catalog:
    """The shipped catalogue for one crop ("rice"), cached; restart the server
    after editing a JSON file. Without a crop: only what is common to all crops."""
    return _cached_catalog(_crop_key(crop))
