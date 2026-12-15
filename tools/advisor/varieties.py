"""Variety records for the farmer app: which rice varieties we can score, their
duration class, their home districts (resolved to the Survey of India districts
the climate data uses) and their traits as the dotted paths the rule engine reads.

Records come from the extraction output in json/*.json (the same records the
MongoDB `varieties` collection is loaded from). VARIETY_JSON_DIR overrides it.
"""

from __future__ import annotations

import difflib
import glob
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from tools.district_aliases import normalize, resolve_alias
from tools.era5.crop_config import classify_duration

ROOT = Path(__file__).resolve().parents[2]
JSON_DIR = Path(os.environ.get("VARIETY_JSON_DIR", ROOT / "json"))
CROP_WORDS = ("rice", "paddy")
FUZZY_CUTOFF = 0.75   # spelling slips (Khamam/Khammam), only among the record's own states' districts
NESTED = ("agronomic_attributes", "dus_grouping")


@dataclass
class Variety:
    key: str                     # reg no, or denomination when a record has none
    name: str
    duration: Optional[str]      # "short" | "medium" | "long" | None
    homes: list[str]             # resolved SOI district names
    unresolved: list[str]        # home district names we could not place
    traits: dict                 # dotted path -> value, what the rule engine reads
    info: dict = field(default_factory=dict)   # season, maturity, irrigation, ... for display

    @property
    def scorable(self) -> bool:
        return bool(self.duration and self.homes)


class DistrictIndex:
    """The SOI district names of the climate data, with their state and code,
    and a resolver for district names as variety records spell them."""

    def __init__(self, rows: dict[str, dict]):
        self.state_of = {n: (r.get("ADM1_NAME") or "").strip() for n, r in rows.items()}
        self.code_of = {n: int(float(r["ADM2_CODE"])) for n, r in rows.items() if r.get("ADM2_CODE") not in (None, "")}
        self.names = set(rows)
        self._by_norm: dict[str, list[str]] = defaultdict(list)
        for n in self.names:
            self._by_norm[normalize(n)].append(n)
            if "(" in n:   # "Bolangir (Balangir)": the bracket is a second spelling, or the state
                base, alt = n.split("(", 1)
                self._by_norm[normalize(base)].append(n)
                self._by_norm[normalize(alt.rstrip(")"))].append(n)

    def by_state(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = defaultdict(list)
        for n, s in self.state_of.items():
            out[s].append(n)
        return {s: sorted(v) for s, v in sorted(out.items())}

    def resolve(self, name: str, states: list[str] | None = None) -> tuple[Optional[str], str]:
        """(SOI district or None, how). Tries exact, known renames, spelling
        without punctuation/case (and bracketed alternatives), then a close
        spelling among the districts of the record's own states."""
        name = (name or "").strip()
        if not name:
            return None, "empty"
        if name in self.names:
            return name, "exact"
        alias = resolve_alias(name, self.names)
        if alias:
            return alias, "alias"
        states = {s.strip().lower() for s in (states or []) if s}
        cands = sorted(set(self._by_norm.get(normalize(name), [])))
        if len(cands) > 1 and states:
            cands = [c for c in cands if self.state_of.get(c, "").lower() in states]
        if len(cands) == 1:
            return cands[0], "spelling"
        if states:
            pool = {normalize(n): n for n in self.names if self.state_of.get(n, "").lower() in states}
            close = difflib.get_close_matches(normalize(name), list(pool), n=1, cutoff=FUZZY_CUTOFF)
            if close:
                return pool[close[0]], "close spelling"
        return None, "unknown"


def load_records(json_dir: Path | str = JSON_DIR) -> list[dict]:
    recs: list[dict] = []
    for path in sorted(glob.glob(str(Path(json_dir) / "*.json"))):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        recs.extend(r for r in (data if isinstance(data, list) else []) if isinstance(r, dict))
    return recs


def is_crop(record: dict, words=CROP_WORDS) -> bool:
    return any(w in str(record.get("crop_name") or "").lower() for w in words)


def is_kharif(record: dict) -> bool:
    season = record.get("season") or []
    season = season if isinstance(season, list) else [season]
    return not season or any("kharif" in str(s).lower() for s in season)


def flatten_traits(record: dict) -> dict:
    """Top-level scalar fields as-is, plus agronomic_attributes.* and dus_grouping.*."""
    out = {k: v for k, v in record.items() if isinstance(v, (str, int, float)) and v not in ("", None)}
    for parent in NESTED:
        for k, v in (record.get(parent) or {}).items():
            if isinstance(v, (str, int, float)) and v not in ("", None):
                out[f"{parent}.{k}"] = v
    return out


def _key(record: dict) -> str:
    return str(record.get("reg_no") or "").strip() or str(record.get("denomination") or "").strip()


def build_varieties(records: list[dict], index: DistrictIndex) -> tuple[list[Variety], dict]:
    """Kharif rice varieties, one per registration (the latest record wins),
    with counts of why the others cannot be scored."""
    latest: dict[str, dict] = {}
    for r in records:
        if not is_crop(r) or not is_kharif(r):
            continue
        k = _key(r)
        if k and (k not in latest or str(r.get("year") or "") >= str(latest[k].get("year") or "")):
            latest[k] = r

    out: list[Variety] = []
    counts = {"records": len(latest), "scorable": 0, "no_duration": 0, "no_home_district": 0,
              "home_not_placed": 0, "home_names_placed": 0, "home_names_unplaced": 0}
    for k, r in latest.items():
        ag = r.get("agronomic_attributes") or {}
        dur = classify_duration(ag.get("days_to_flowering"), ag.get("days_to_maturity"), r.get("maturity"))
        homes, unresolved = [], []
        for d in r.get("districts") or []:
            hit, _ = index.resolve(str(d), r.get("states"))
            if hit:
                if hit not in homes:
                    homes.append(hit)
            else:
                unresolved.append(str(d))
        counts["home_names_placed"] += len(homes)
        counts["home_names_unplaced"] += len(unresolved)
        v = Variety(
            key=k, name=str(r.get("denomination") or k), duration=dur.lower() if dur else None,
            homes=homes, unresolved=unresolved, traits=flatten_traits(r),
            info={"reg_no": r.get("reg_no"), "season": r.get("season"), "maturity": r.get("maturity"),
                  "irrigation": r.get("irrigation"), "states": r.get("states"), "districts": r.get("districts"),
                  "days_to_flowering": ag.get("days_to_flowering"), "days_to_maturity": ag.get("days_to_maturity"),
                  "variety_type": r.get("variety_type"), "applicant": r.get("applicant")},
        )
        if not v.duration:
            counts["no_duration"] += 1
        elif not r.get("districts"):
            counts["no_home_district"] += 1
        elif not homes:
            counts["home_not_placed"] += 1
        else:
            counts["scorable"] += 1
        out.append(v)
    return out, counts
