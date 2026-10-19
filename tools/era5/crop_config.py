"""
CropConfig — loads a crop/duration JSON config and exposes it as typed dataclasses.

Each config file (e.g. rice_short.json) encodes one (crop × duration) combination:
stage windows, feature lists, thresholds, and MongoDB query.

Season field ("kharif"/"rabi") tells the pipeline how to anchor the season start:
  kharif → monsoon onset date (detected from ERA5 rainfall)
  rabi   → fixed calendar date (e.g. Nov/Dec transplanting)

Adding a new crop or duration means writing a new JSON — no Python changes needed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# Maps simplified output feature names (used in JSON) to ERA5 source field names
# returned by _agg_window(). Used in _stage_features() to look up raw values.
FEATURE_SOURCE_MAP: dict[str, str] = {
    "rainfall_mm":      "precipitation_mm",
    "soil_moisture":    "soil_moisture_m3m3",
    "solar_MJ":         "solar_radiation_MJ_m2",
    "relative_humidity":"relative_humidity_pct",
    "GDD":              "gdd",               # computed in _stage_features
    "water_balance_mm": "water_balance_mm",  # computed in _stage_features
    "temp_mean_C":      "temp_mean_C",
    "temp_max_C":       "temp_max_C",        # stage-window max of weekly max (build_stage_vectors)
    "heat_stress_days": "heat_stress_days",
    "warm_night_index": "warm_night_index",  # computed in _stage_features
}


@dataclass
class StageConfig:
    number: int
    slug: str        # "s1" … "s7"
    name: str
    phase: str
    day_start: int
    day_end: int
    features: list[str]   # simplified output names matching FEATURE_SOURCE_MAP
    is_critical: bool = False


@dataclass
class CropConfig:
    crop: str
    season: str            # "kharif" | "rabi"
    duration_class: str    # "Short" | "Medium" | "Long"
    total_days: int
    mongodb_crop_regex: str
    classification: dict
    thresholds: dict
    stages: list[StageConfig]
    # col_name → source_key in simplified feature dict (e.g. "season_GDD_total" → "GDD")
    season_features: dict[str, str]
    # feature col_name → max abs difference allowed to count as "matched" in
    # climate_similarity.py. Cols absent here don't participate in scoring.
    similarity_thresholds: dict[str, float] = field(default_factory=dict)
    # feature col_name → weight applied to that column's match(c) in the
    # weighted score (climate_similarity.py). Cols absent here default to 1.0.
    similarity_weights: dict[str, float] = field(default_factory=dict)

    @property
    def stage_by_slug(self) -> dict[str, StageConfig]:
        return {s.slug: s for s in self.stages}

    @property
    def stage_by_name(self) -> dict[str, StageConfig]:
        return {s.name: s for s in self.stages}

    @property
    def all_feature_cols(self) -> list[str]:
        """All feature column names in output CSV order (stage features then season features)."""
        cols: list[str] = []
        for s in self.stages:
            cols.extend(f"{s.slug}_{f}" for f in s.features)
        cols.extend(self.season_features.keys())
        return cols


def load_config(path: str | Path) -> CropConfig:
    """Load and validate a crop config JSON, returning a CropConfig instance."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    stages = [
        StageConfig(
            number=s["number"],
            slug=s["slug"],
            name=s["name"],
            phase=s["phase"],
            day_start=s["day_start"],
            day_end=s["day_end"],
            features=s["features"],
            is_critical=s.get("is_critical", False),
        )
        for s in data["stages"]
    ]

    return CropConfig(
        crop=data["crop"],
        season=data["season"],
        duration_class=data["duration_class"],
        total_days=data["total_days"],
        mongodb_crop_regex=data["mongodb_crop_regex"],
        classification=data["classification"],
        thresholds=data["thresholds"],
        stages=stages,
        season_features=data["season_features"],
        similarity_thresholds=data.get("similarity_thresholds", {}),
        similarity_weights=data.get("similarity_weights", {}),
    )


# ── Duration classification ────────────────────────────────────────────────────
# Moved here from paddy_stages.py so crop_config is the single source of
# truth for all crop logic. Thresholds match classification sections in the JSON.

def classify_duration(
    days_to_flowering: Optional[int | float] = None,
    days_to_maturity:  Optional[int | float] = None,
    maturity_text:     Optional[str] = None,
) -> Optional[str]:
    """
    Classify a rice variety as "Short", "Medium", or "Long".
    Returns None when no reliable signal is available — caller should skip.

    Priority order:
    1. days_to_flowering (most precise)
       Short dtf < 82  |  Medium 82–99  |  Long >= 99
    2. days_to_maturity
       Short dtm <= 115  |  Medium 115–143  |  Long > 143
    3. maturity text: Early → Short, Medium → Medium, Late → Long
    4. None — unknown
    """
    if days_to_flowering is not None:
        dtf = int(days_to_flowering)
        if 45 <= dtf <= 130:            # sanity range — reject extraction errors
            if dtf < 82:   return "Short"
            elif dtf < 99: return "Medium"
            else:          return "Long"

    if days_to_maturity is not None:
        dtm = int(days_to_maturity)
        if 80 <= dtm <= 200:            # sanity range — reject e.g. DTM=6
            if dtm <= 115:  return "Short"
            elif dtm <= 143: return "Medium"
            else:            return "Long"

    if maturity_text:
        key = maturity_text.strip().lower()
        if "early" in key:  return "Short"
        if "late"  in key:  return "Long"
        if "medium" in key: return "Medium"

    return None
