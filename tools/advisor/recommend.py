"""Every scorable rice variety, scored for one farmer's district.

District Scoring turned around: there a variety's home district is the source
and every district a target; here the farmer's district is the one target and
each variety's home districts are the sources. A variety takes its best home
district. Match % = climate (coverage method) combined with soil (soft cosine),
exactly as the District Scoring page computes it with its defaults.

The checks are the rule engine's filters on the farmer's district, with the
variety's own traits and the farmer's answers:
  water_regime / establishment_method  -> a rule's farm_context may skip it
  sowing ("on_time" | "1_week_late" | "2_weeks_late") -> which onset case's
      seasons the checks read (all three when unknown). The climate match
      always uses all seasons.
Checks annotate; they never change the order.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional

from tools.era5 import config as era5_config, suitability_vector
from tools.era5.climate_similarity import discover_years
from tools.era5.crop_config import load_config
from tools.era5.district_suitability import collect_vectors, district_codes, rank_targets
from tools.era5.suitability_vector import load_stage_features
from tools.rules.catalog import get_catalog
from tools.rules.engine import apply_rules
from tools.rules.frame import Frame
from tools.soilgrids import soil_similarity

from .varieties import DistrictIndex, Variety, build_varieties, load_records

ROOT = Path(__file__).resolve().parents[2]
CROP = "rice"
DURATIONS = ("short", "medium", "long")
CONFIG_IDS = {d: f"rice_{d}_kharif" for d in DURATIONS}
WINDOW = 5                 # years, source and target, as the District Scoring defaults
THRESHOLD = 50.0
METHOD = "coverage"
SOWING_OFFSETS = {"on_time": (0,), "1_week_late": (1,), "2_weeks_late": (2,)}
FARM_KEYS = ("water_regime", "establishment_method", "land_type")   # farmer answers (variables.json ids) rules read
RULE_ORDER = ("rain_until_harvest", "land_water_depth", "water_fit", "transplant_shock",
              "heat_at_anthesis", "dry_before_flowering", "heat_and_drought_together")


class Advisor:
    def __init__(self, records: Optional[list[dict]] = None, config_dir: Path = ROOT / "tools/era5/crops"):
        self.configs = {d: load_config(config_dir / f"{cid}.json") for d, cid in CONFIG_IDS.items()}
        self.years = {d: discover_years(c) for d, c in self.configs.items()}
        any_cfg = self.configs["medium"]
        latest = self.years["medium"][-1]
        self.index = DistrictIndex(load_stage_features(latest, any_cfg, 0))
        self.catalog = get_catalog(CROP)
        rules = [r for r in self.catalog.rules.values() if r.get("enabled", True)]
        self.rules = sorted(rules, key=lambda r: RULE_ORDER.index(r["id"]) if r["id"] in RULE_ORDER else 99)
        self.varieties, self.counts = build_varieties(records if records is not None else load_records(), self.index)
        self.by_key = {v.key: v for v in self.varieties}

        self.cluster_set = soil_similarity.cluster_set_for(CROP)
        self.soil_on = bool(self.cluster_set) and not soil_similarity.missing_files(self.cluster_set) and \
            suitability_vector.STAGE_FEATURES_DIR.resolve() == era5_config.STAGE_FEATURES_DIR.resolve()
        self.codes = {d: district_codes(self.years[d][-WINDOW:], c) for d, c in self.configs.items()}
        self._climate: dict[tuple, Optional[float]] = {}
        self._soil: dict[int, dict] = {}
        self._frames: dict[tuple, Frame] = {}
        self._lock = threading.Lock()

    # ── pieces ──────────────────────────────────────────────────────────────

    def _windows(self, duration: str) -> tuple[int, list[int]]:
        years = self.years[duration]
        return years[-1], years[-WINDOW:]   # reference year = latest; source = 5 years before it

    def climate_pct(self, duration: str, home: str, target: str) -> Optional[float]:
        key = (duration, home, target)
        if key not in self._climate:
            ref, target_years = self._windows(duration)
            try:
                res = rank_targets(home, ref, self.configs[duration], target_districts=[target],
                                   threshold=THRESHOLD, source_window=WINDOW, target_years=target_years,
                                   top_n=1, method=METHOD)
                self._climate[key] = res[0]["coverage_pct"] if res else None
            except ValueError:
                self._climate[key] = None
        return self._climate[key]

    def soil_pct(self, home: str, target: str) -> Optional[float]:
        if not self.soil_on:
            return None
        hc, tc = self.index.code_of.get(home), self.index.code_of.get(target)
        if hc is None or tc is None:
            return None
        if hc not in self._soil:
            self._soil[hc] = soil_similarity.soil_scores(self.cluster_set, hc, "soft")
        return self._soil[hc].get(tc)

    def match(self, duration: str, home: str, target: str) -> dict:
        if home == target:   # rank_targets never scores a district against itself; it is the same place
            return {"home": home, "home_state": self.index.state_of.get(home), "climate_pct": 100.0,
                    "soil_pct": 100.0, "match_pct": 100.0, "soil_missing": False, "same_district": True}
        climate = self.climate_pct(duration, home, target)
        soil = self.soil_pct(home, target)
        final = soil_similarity.combine(climate, soil) if climate is not None and soil is not None else None
        return {"home": home, "home_state": self.index.state_of.get(home), "climate_pct": climate,
                "soil_pct": soil, "match_pct": final if final is not None else climate,
                "soil_missing": climate is not None and final is None, "same_district": False}

    def frame(self, duration: str, target: str, offsets: tuple[int, ...]) -> Frame:
        key = (duration, target, offsets)
        if key not in self._frames:
            cfg = self.configs[duration]
            _, target_years = self._windows(duration)
            rows = [v["row"] for v in collect_vectors(target, target_years, cfg, set(self.years[duration]))
                    if v["offset"] in offsets]
            self._frames[key] = Frame(rows, config=cfg, catalog=self.catalog, district=target)
        return self._frames[key]

    @staticmethod
    def farm_answers(farm: dict) -> dict:
        return {k: farm[k] for k in FARM_KEYS if farm.get(k)}

    @staticmethod
    def offsets(farm: dict) -> tuple[int, ...]:
        return SOWING_OFFSETS.get(farm.get("sowing") or "", (0, 1, 2))

    def checks(self, v: Variety, target: str, farm: dict, full: bool = False) -> list[dict]:
        cfg = self.configs[v.duration]
        frame = self.frame(v.duration, target, self.offsets(farm))
        results = apply_rules(self.rules, crop=CROP, traits=v.traits, vectors=frame, catalog=self.catalog,
                              config=cfg, farm=self.farm_answers(farm))
        if full:
            return results
        return [{"rule_id": r["rule_id"], "status": r["status"], "reason": r["reason"],
                 "missing": r.get("missing", []), "farm_skip": r.get("farm_skip")} for r in results]

    # ── public ──────────────────────────────────────────────────────────────

    def resolve_target(self, district: str, state: Optional[str] = None) -> str:
        hit, _ = self.index.resolve(district, [state] if state else None)
        if not hit:
            raise KeyError(f"Unknown district {district!r}")
        return hit

    def recommend(self, district: str, farm: Optional[dict] = None, duration: str = "all") -> dict:
        start = time.perf_counter()
        farm = farm or {}
        target = self.resolve_target(district)
        # "all", one class, or a list such as "short,medium" (a harvest window keeps every shorter class too)
        wanted = DURATIONS if duration in ("all", "", None) else tuple(d.strip() for d in duration.split(",") if d.strip())
        rows = []
        with self._lock:
            for v in self.varieties:
                if not v.scorable or v.duration not in wanted:
                    continue
                scored = [self.match(v.duration, h, target) for h in v.homes]
                scored = [s for s in scored if s["match_pct"] is not None]
                if not scored:
                    continue
                own = [s for s in scored if s["home"] == target]
                best = own[0] if own else max(scored, key=lambda s: (s["match_pct"], s["climate_pct"] or 0))
                checks = self.checks(v, target, farm)
                rows.append({"key": v.key, "name": v.name, "duration": v.duration, **best,
                             "home_count": len(v.homes), "grown_here": target in v.homes,
                             "checks": checks,
                             "warnings": sum(1 for c in checks if c["status"] in ("flagged", "excluded", "penalized"))})
        # A variety registered for this very district is direct evidence, so it
        # leads; the rest follow by match. Checks never change this order.
        rows.sort(key=lambda r: (r["grown_here"], r["match_pct"], r["climate_pct"] or 0), reverse=True)
        status_counts: dict[str, dict] = {r["id"]: {} for r in self.rules}
        for row in rows:
            for c in row["checks"]:
                status_counts[c["rule_id"]][c["status"]] = status_counts[c["rule_id"]].get(c["status"], 0) + 1
        return {"district": target, "state": self.index.state_of.get(target), "farm": farm,
                "duration": duration or "all", "results": rows, "status_counts": status_counts,
                "coverage": self.counts, "soil_used": self.soil_on,
                "elapsed_ms": round((time.perf_counter() - start) * 1000, 1)}

    def variety_detail(self, key: str, district: str, farm: Optional[dict] = None) -> dict:
        farm = farm or {}
        v = self.by_key.get(key)
        if v is None:
            raise KeyError(f"Unknown variety {key!r}")
        target = self.resolve_target(district)
        with self._lock:
            homes = sorted((self.match(v.duration, h, target) for h in v.homes) if v.duration else [],
                           key=lambda s: (s["match_pct"] is not None, s["match_pct"] or 0), reverse=True)
            checks = self.checks(v, target, farm, full=True) if v.scorable else []
        traits = {}
        for name, attr in self.catalog.attributes.items():
            value = next((v.traits.get(p) for p in attr["sources"] if v.traits.get(p) not in (None, "")), None)
            traits[name] = {"label": attr.get("label") or attr.get("name"), "label_hi": attr.get("label_hi"),
                            "value": value}
        return {"key": v.key, "name": v.name, "duration": v.duration, "district": target,
                "state": self.index.state_of.get(target), "homes": homes, "unplaced_homes": v.unresolved,
                "checks": checks, "traits": traits, "info": v.info}
