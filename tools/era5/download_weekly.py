"""
Step 4a — Download the merged annual ERA5 weekly GEE asset to a local CSV.

Reads from era5_weekly_{year} (the single asset produced by merge_weekly.py).
Fetches in batches so GEE response limits are not hit.

Output: era5/weekly/ERA5_weekly_{year}.csv

Usage:
    python -m tools.era5.download_weekly --year 2025
"""

from __future__ import annotations

import argparse
import csv
import sys

from .config import GEE_PROJECT, weekly_asset_id
from .aggregate import ERA5_DATA_DIR

WEEKLY_DIR = ERA5_DATA_DIR / "weekly"

WEEKLY_COLUMNS = [
    "year", "week_num", "week_start",
    "ADM1_NAME", "ADM2_NAME", "ADM2_CODE",
    "weekly_precip_mm", "weekly_pet_mm",
    "weekly_temp_mean_C", "weekly_temp_max_C", "weekly_temp_min_C",
    "weekly_rh_pct", "weekly_soil_moisture_m3m3", "weekly_solar_MJ_m2",
    "weekly_wind_speed_mps", "weekly_pressure_hPa",
    "water_balance_mm", "mai", "weekly_gdd",
    "heat_stress_days", "rainy_days", "dry_days",
    "longest_dry_spell", "rainfall_intensity", "heavy_rain_days",
]


def _init_ee():
    try:
        import ee
    except ImportError:
        print("ERROR: pip install earthengine-api")
        sys.exit(1)
    try:
        ee.Initialize(project=GEE_PROJECT)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=GEE_PROJECT)
    return ee


def download(year: int, batch: int = 3000):
    ee = _init_ee()

    asset_id = weekly_asset_id(year)
    out_path = WEEKLY_DIR / f"ERA5_weekly_{year}.csv"
    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)

    print(f"\nConnecting to {asset_id}...")
    fc   = ee.FeatureCollection(asset_id)
    size = fc.size().getInfo()
    print(f"  {size} features found. Downloading in batches of {batch}...")

    all_records: list[dict] = []
    for start in range(0, size, batch):
        feats = ee.List(fc.toList(batch, start)).getInfo()
        for feat in feats:
            all_records.append(feat.get("properties", {}))
        pct = min(100, int((start + batch) / size * 100))
        print(f"  {len(all_records)}/{size} rows ({pct}%)", end="\r", flush=True)

    print(f"\n  Download complete: {len(all_records)} rows")

    # Write CSV: canonical columns first, then any extras GEE added
    extra = [c for c in (all_records[0] if all_records else {}) if c not in WEEKLY_COLUMNS]
    fieldnames = WEEKLY_COLUMNS + extra

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(all_records)

    print(f"Saved → {out_path}")
    return out_path


def main():
    parser = argparse.ArgumentParser(description="Download merged ERA5 weekly GEE asset to CSV")
    parser.add_argument("--year",  type=int, default=2025)
    parser.add_argument("--batch", type=int, default=3000,
                        help="Rows per GEE batch request (default: 3000)")
    args = parser.parse_args()
    download(args.year, args.batch)


if __name__ == "__main__":
    main()
