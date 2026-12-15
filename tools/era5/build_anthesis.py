"""
Build the anthesis temperature dataset from the morning readings.

For each district, year, duration class and onset offset: the highest air
temperature within a chosen morning window across the flowering-stage dates.
A filter reads this file through its own source; nothing else depends on it.

Input:  era5/morning_soi/ERA5_morning_{year}.csv (tools/era5/export_morning.py)
        era5/stage_features_soi/ (for each row's onset week)
Output: era5/anthesis_soi/anthesis_{year}_{duration}_{crop}_on{offset}.csv
        era5/anthesis_soi/manifest.json (window and how many rows have values)

Stage dates follow the same rule as tools/rules/loaders/solar.py: stage 1 starts
on 1 January + (onset week - 1) x 7 days, and a stage runs day_start to day_end.

Usage:
    python -m tools.era5.build_anthesis --years 2021 2022 2023 2024 2025
    python -m tools.era5.build_anthesis --years 2024 --window t_0830 t_0930 t_1030
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from .config import STAGE_FEATURES_DIR, _ERA5_DATA_DIR
from .export_morning import BANDS, MORNING_DIR

OUT_DIR = _ERA5_DATA_DIR / "anthesis_soi"
CROPS_DIR = Path(__file__).parent / "crops"
DEFAULT_WINDOW = ["t_0930", "t_1030", "t_1130"]
OFFSETS = (0, 1, 2)
FLOWERING_SLUG = "s5"


def _number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def load_morning(path: Path, window: list[str]) -> dict:
    """{(ADM2_CODE, date): highest window reading}. A day with no readings is left out."""
    by_day = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            values = [v for v in (_number(r.get(b)) for b in window) if v is not None]
            if values:
                by_day[(str(int(float(r["ADM2_CODE"]))), date.fromisoformat(r["date"]))] = max(values)
    return by_day


def window_tmax(by_day: dict, code: str, year: int, onset_week: int, day_start: int, day_end: int):
    """Highest reading across the stage's dates, or None if none has data."""
    stage_one = date(year, 1, 1) + timedelta(days=(onset_week - 1) * 7)
    values = [by_day[(code, stage_one + timedelta(days=d))]
              for d in range(day_start, day_end + 1) if (code, stage_one + timedelta(days=d)) in by_day]
    return round(max(values), 3) if values else None


def build(years: list[int], window: list[str], morning_dir: Path = MORNING_DIR, stage_dir: Path = STAGE_FEATURES_DIR,
          out_dir: Path = OUT_DIR, crops_dir: Path = CROPS_DIR) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict = defaultdict(lambda: [0, 0])
    configs = sorted(crops_dir.glob("rice_*_kharif.json"))
    for year in years:
        by_day = load_morning(morning_dir / f"ERA5_morning_{year}.csv", window)
        for cfg_path in configs:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            duration, crop = cfg["duration_class"].lower(), cfg["crop"].lower()
            stage = next(s for s in cfg["stages"] if s["slug"] == FLOWERING_SLUG)
            for offset in OFFSETS:
                name = f"{year}_{duration}_{crop}_on{offset}.csv"
                rows = []
                with open(stage_dir / f"era5_stage_features_{name}", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        code, week = str(int(float(r["ADM2_CODE"]))), _number(r["monsoon_onset_week"])
                        value = None if week is None else window_tmax(by_day, code, year, int(week), stage["day_start"], stage["day_end"])
                        rows.append({"ADM2_CODE": code, "s5_anthesis_tmax_C": value})
                        counts[year][0] += value is not None
                        counts[year][1] += 1
                with open(out_dir / f"anthesis_{name}", "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=["ADM2_CODE", "s5_anthesis_tmax_C"])
                    writer.writeheader()
                    writer.writerows(rows)
    manifest = {"window_columns": window, "stage": FLOWERING_SLUG,
                "rows_with_value": {str(y): {"with_value": a, "total": b} for y, (a, b) in counts.items()}}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build anthesis-window Tmax per district, year and sowing case")
    parser.add_argument("--years", type=int, nargs="+", required=True)
    parser.add_argument("--window", nargs="+", default=DEFAULT_WINDOW, choices=BANDS)
    args = parser.parse_args()
    print(json.dumps(build(args.years, args.window), indent=2))


if __name__ == "__main__":
    main()
