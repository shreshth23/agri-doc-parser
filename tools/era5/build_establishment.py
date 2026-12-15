"""
Build the establishment-stage heat and humidity dataset from the weekly ERA5 files.

For each district, year, duration class and onset offset: the highest weekly
maximum temperature and the mean relative humidity over the establishment
stage (s1). The transplant-shock filter reads this file through its own
source; nothing else depends on it. No Earth Engine is needed.

Input:  era5/weekly_soi/ERA5_weekly_{year}.csv
        era5/stage_features_soi/ (for each row's onset week)
Output: era5/establishment_soi/establishment_{year}_{duration}_{crop}_on{offset}.csv
        era5/establishment_soi/manifest.json

Stage weeks follow the rule the stage features use: the onset week is week 0
of the crop, and a stage covers weeks day_start // 7 to day_end // 7.

Usage:
    python -m tools.era5.build_establishment --years 2021 2022 2023 2024 2025
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from .config import STAGE_FEATURES_DIR, _ERA5_DATA_DIR

WEEKLY_DIR = _ERA5_DATA_DIR / "weekly_soi"
OUT_DIR = _ERA5_DATA_DIR / "establishment_soi"
CROPS_DIR = Path(__file__).parent / "crops"
OFFSETS = (0, 1, 2)
STAGE_SLUG = "s1"
COLUMNS = ["ADM2_CODE", "s1_temp_max_C", "s1_rh_pct"]


def _number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def load_weekly(path: Path) -> dict:
    """{(ADM2_CODE, week_num): (weekly max temperature, weekly relative humidity)}."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("ADM2_CODE") in ("", None):
                continue
            out[(str(int(float(r["ADM2_CODE"]))), int(float(r["week_num"])))] = (
                _number(r.get("weekly_temp_max_C")), _number(r.get("weekly_rh_pct")))
    return out


def stage_values(weekly: dict, code: str, onset_week: int, day_start: int, day_end: int):
    """(highest weekly Tmax, mean weekly RH) over the stage's weeks; None where no week has data."""
    weeks = [weekly[(code, w)] for w in range(onset_week + day_start // 7, onset_week + day_end // 7 + 1) if (code, w) in weekly]
    tmax = [t for t, _ in weeks if t is not None]
    rh = [h for _, h in weeks if h is not None]
    return (round(max(tmax), 3) if tmax else None, round(sum(rh) / len(rh), 3) if rh else None)


def build(years: list[int], weekly_dir: Path = WEEKLY_DIR, stage_dir: Path = STAGE_FEATURES_DIR,
          out_dir: Path = OUT_DIR, crops_dir: Path = CROPS_DIR) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict = defaultdict(lambda: [0, 0])
    configs = sorted(crops_dir.glob("rice_*_kharif.json"))
    for year in years:
        weekly = load_weekly(weekly_dir / f"ERA5_weekly_{year}.csv")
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
                        tmax, rh = (None, None) if week is None else stage_values(weekly, code, int(week), stage["day_start"], stage["day_end"])
                        rows.append({"ADM2_CODE": code, "s1_temp_max_C": tmax, "s1_rh_pct": rh})
                        counts[year][0] += tmax is not None and rh is not None
                        counts[year][1] += 1
                with open(out_dir / f"establishment_{name}", "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=COLUMNS)
                    writer.writeheader()
                    writer.writerows(rows)
    manifest = {"stage": STAGE_SLUG, "from": "era5/weekly_soi (weekly_temp_max_C, weekly_rh_pct)",
                "rows_with_value": {str(y): {"with_value": a, "total": b} for y, (a, b) in counts.items()}}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build establishment-stage Tmax and humidity per district, year and sowing case")
    parser.add_argument("--years", type=int, nargs="+", required=True)
    print(json.dumps(build(parser.parse_args().years), indent=2))


if __name__ == "__main__":
    main()
