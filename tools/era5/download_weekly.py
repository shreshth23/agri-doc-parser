"""
Step 4a — Download a year of ERA5 weekly data from GEE to a local CSV.

Reads era5_soi_weekly_{year} (merge_weekly.py's annual asset) when it exists,
otherwise the four quarterly assets era5_soi_weekly_{year}_q1..q4 straight
from export_weekly.py. The merge only stacks those four, so the CSV is the
same either way and the merge export (one more queued GEE task per year) can
be skipped. Fetches in batches so GEE response limits are not hit.

Output: era5/weekly_soi/ERA5_weekly_{year}.csv

Usage:
    python -m tools.era5.download_weekly --year 2025
"""

from __future__ import annotations

import argparse
import csv
import sys

from .config import GEE_PROJECT, WEEKLY_DIR, quarterly_weekly_asset_id, weekly_asset_id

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


def _exists(ee, asset_id: str) -> bool:
    try:
        ee.data.getAsset(asset_id)
        return True
    except Exception:
        return False


def _source_assets(ee, year: int) -> list[str]:
    """The merged annual asset, else all four quarterly ones."""
    merged = weekly_asset_id(year)
    if _exists(ee, merged):
        return [merged]
    quarters = [quarterly_weekly_asset_id(year, q) for q in range(1, 5)]
    missing = [a.split("/")[-1] for a in quarters if not _exists(ee, a)]
    if missing:
        print(f"ERROR: {merged.split('/')[-1]} not found, and quarterly assets missing: {', '.join(missing)}")
        sys.exit(1)
    return quarters


def _fetch(ee, asset_id: str, batch: int) -> list[dict]:
    # Properties only: the SOI weekly features carry their district's full
    # outline (~1 MB each), which overflows GEE's response limit.
    fc   = ee.FeatureCollection(asset_id).select([".*"], None, False)
    size = fc.size().getInfo()
    print(f"  {asset_id.split('/')[-1]}: {size} features, batches of {batch}")
    records: list[dict] = []
    for start in range(0, size, batch):
        feats = ee.List(fc.toList(batch, start)).getInfo()
        records.extend(feat.get("properties", {}) for feat in feats)
        pct = min(100, int((start + batch) / size * 100))
        print(f"    {len(records)}/{size} rows ({pct}%)", end="\r", flush=True)
    print()
    return records


def download(year: int, batch: int = 3000):
    ee = _init_ee()

    out_path = WEEKLY_DIR / f"ERA5_weekly_{year}.csv"
    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)

    all_records: list[dict] = []
    for asset_id in _source_assets(ee, year):
        all_records.extend(_fetch(ee, asset_id, batch))

    print(f"  Download complete: {len(all_records)} rows")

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
    parser = argparse.ArgumentParser(description="Download a year of ERA5 weekly GEE data to CSV")
    parser.add_argument("--year",  type=int, default=2025)
    parser.add_argument("--batch", type=int, default=3000,
                        help="Rows per GEE batch request (default: 3000)")
    args = parser.parse_args()
    download(args.year, args.batch)


if __name__ == "__main__":
    main()
