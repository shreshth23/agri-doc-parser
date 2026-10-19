"""The base source: ERA5-Land growth-stage features (era5/stage_features/*.csv).

The frame's rows ARE these rows, so this loader never fills anything in — it
only says which variables exist, taken from the crop config's own feature list
so a column added to a crop JSON is usable by signals with no change here.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Optional

from . import REPO_ROOT, Source

CROPS_DIR = REPO_ROOT / "tools" / "era5" / "crops"

# Columns every stage-feature row carries besides the per-stage features.
ROW_COLUMNS = {
    "duration_class": {"unit": "class", "description": "Duration class of the crop configuration (short / medium / long)"},
    "duration_days": {"unit": "days", "description": "Total crop duration of the configuration"},
    "year": {"unit": "year", "description": "Season year of the row"},
    "onset_offset": {"unit": "weeks", "description": "Weeks after detected monsoon onset that stage 1 is anchored (0, 1 or 2)"},
    "monsoon_onset_week": {"unit": "week", "description": "Week of the year stage 1 starts (onset week + offset; week 1 = 1-7 Jan)"},
}

_UNITS = {
    "rainfall_mm": "mm", "water_balance_mm": "mm", "soil_moisture": "m3/m3",
    "temp_mean_C": "C", "temp_max_C": "C", "GDD": "C day", "solar_MJ": "MJ/m2",
    "heat_stress_days": "days", "relative_humidity": "%", "warm_night_index": "days",
}


@lru_cache
def crop_configs(crop: Optional[str] = None) -> tuple:
    """Crop configurations in tools/era5/crops — all of them, or one crop's
    (every duration class and season of "rice")."""
    from tools.era5.crop_config import load_config
    configs = tuple(load_config(path) for path in sorted(CROPS_DIR.glob("*.json")))
    return configs if crop is None else tuple(c for c in configs if c.crop.lower() == crop.lower())


def _config_variables(config) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for stage in config.stages:
        for feature in stage.features:
            out[f"{stage.slug}_{feature}"] = {
                "unit": _UNITS.get(feature, ""), "stage": stage.slug,
                "description": f"{feature} over the {stage.name} stage window",
            }
    for column, feature in config.season_features.items():
        out[column] = {"unit": _UNITS.get(feature, ""), "stage": "season",
                       "description": f"{feature} over the whole crop season"}
    return out


class Era5StageSource(Source):
    is_base = True

    def variables(self, config=None) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for cfg in ([config] if config is not None else crop_configs(self.crop)):
            out.update(_config_variables(cfg))
        out.update(ROW_COLUMNS)
        out.update(self.decl.get("provides") or {})
        return out

    def value(self, variable: str, row: dict, config) -> Any:
        return row.get(variable)
