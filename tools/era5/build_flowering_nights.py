"""
Build the flowering-stage night temperature dataset from the weekly ERA5 files.

For each district, year, duration class and onset offset: the coldest weekly
minimum temperature over the flowering stage (s5), and the mean of those weekly
minima. The cold-nights filter reads this file through its own source; nothing
else depends on it. No Earth Engine is needed.

Input:  era5/weekly_soi/ERA5_weekly_{year}.csv (weekly_temp_min_C)
        era5/stage_features_soi/ (for each row's onset week)
Output: era5/flowering_nights_soi/flowering_nights_{year}_{duration}_{crop}_on{offset}.csv
        era5/flowering_nights_soi/manifest.json

Stage weeks follow the rule the stage features use: the onset week is week 0
of the crop, and a stage covers weeks day_start // 7 to day_end // 7.

Usage:
    python -m tools.era5.build_flowering_nights --years 2021 2022 2023 2024 2025
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from .config import STAGE_FEATURES_DIR, _ERA5_DATA_DIR

WEEKLY_DIR = _ERA5_DATA_DIR / "weekly_soi"
OUT_DIR = _ERA5_DATA_DIR / "flowering_nights_soi"
CROPS_DIR = Path(__file__).parent / "crops"
OFFSETS = (0, 1, 2)
STAGE_SLUG = "s5"
COLUMNS = ["ADM2_CODE", "s5_tmin_C", "s5_tmin_mean_C"]


def _number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def load_weekly_tmin(path: Path) -> dict:
    """{(ADM2_CODE, week_num): weekly minimum temperature}."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("ADM2_CODE") in ("", None):
                continue
            out[(str(int(float(r["ADM2_CODE"]))), int(float(r["week_num"])))] = _number(r.get("weekly_temp_min_C"))
    return out


def stage_nights(weekly: dict, code: str, onset_week: int, day_start: int, day_end: int):
    """(coldest weekly minimum, mean of the weekly minima) over the stage's weeks; None where no week has data."""
    values = [weekly[(code, w)] for w in range(onset_week + day_start // 7, onset_week + day_end // 7 + 1)
              if weekly.get((code, w)) is not None]
    if not values:
        return None, None
    return round(min(values), 3), round(sum(values) / len(values), 3)


def build(years: list[int], weekly_dir: Path = WEEKLY_DIR, stage_dir: Path = STAGE_FEATURES_DIR,
          out_dir: Path = OUT_DIR, crops_dir: Path = CROPS_DIR) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict = defaultdict(lambda: [0, 0])
    configs = sorted(crops_dir.glob("rice_*_kharif.json"))
    for year in years:
        weekly = load_weekly_tmin(weekly_dir / f"ERA5_weekly_{year}.csv")
        for cfg_path in configs:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            duration, crop = cfg["duration_class"].lower(), cfg["crop"].lower()
            stage = next(s for s in cfg["stages"] if s["slug"] == STAGE_SLUG)
            for offset in OFFSETS:
                name = f"{year}_{duration}_{crop}_on{offset}.csv"
                rows = []
                with open(stage_dir / f"era5_stage_features_{name}", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        code, week = str(int(float(r["ADM2_CODE"]))), _number(r["monsoon_onset_week"])
                        coldest, mean = (None, None) if week is None else stage_nights(weekly, code, int(week), stage["day_start"], stage["day_end"])
                        rows.append({"ADM2_CODE": code, "s5_tmin_C": coldest, "s5_tmin_mean_C": mean})
                        counts[year][0] += coldest is not None
                        counts[year][1] += 1
                with open(out_dir / f"flowering_nights_{name}", "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=COLUMNS)
                    writer.writeheader()
                    writer.writerows(rows)
    manifest = {"stage": STAGE_SLUG, "from": "era5/weekly_soi (weekly_temp_min_C)",
                "rows_with_value": {str(y): {"with_value": a, "total": b} for y, (a, b) in counts.items()}}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build flowering-stage night temperature per district, year and sowing case")
    parser.add_argument("--years", type=int, nargs="+", required=True)
    print(json.dumps(build(parser.parse_args().years), indent=2))


if __name__ == "__main__":
    main()
