"""
Step 3 — Merge the 4 quarterly weekly assets into one annual asset.

Run after all 4 quarterly tasks from export_weekly.py are COMPLETED.

Output asset: projects/agri-503112/assets/era5_soi_weekly_{year}

Usage:
    python -m tools.era5.merge_weekly --year 2025
    python -m tools.era5.merge_weekly --year 2025 --check
"""

from __future__ import annotations

import argparse
import sys

from .config import GEE_PROJECT, TASK_PREFIX, quarterly_weekly_asset_id, weekly_asset_id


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


def merge(year: int):
    ee = _init_ee()

    quarter_ids = [quarterly_weekly_asset_id(year, q) for q in range(1, 5)]

    print(f"\nChecking quarterly assets for {year}...")
    for qid in quarter_ids:
        try:
            size = ee.FeatureCollection(qid).size().getInfo()
            print(f"  {qid.split('/')[-1]:<35}  {size:>6} features  ✓")
        except Exception as e:
            print(f"  {qid.split('/')[-1]:<35}  NOT FOUND — {e}")
            print("  Aborting. Run missing quarters with export_weekly.py first.")
            sys.exit(1)

    merged = ee.FeatureCollection(
        [ee.FeatureCollection(qid) for qid in quarter_ids]
    ).flatten()

    asset_id  = weekly_asset_id(year)
    task_desc = f"{TASK_PREFIX}_weekly_{year}_merge"

    task = ee.batch.Export.table.toAsset(
        collection=merged, description=task_desc, assetId=asset_id,
    )
    task.start()

    print(f"\nSubmitted: {task_desc}")
    print(f"Output   : {asset_id}")
    print("Monitor  : https://code.earthengine.google.com/tasks")


def check_status(ee, year: int):
    tasks = [t for t in ee.batch.Task.list()
             if f"{TASK_PREFIX}_weekly_{year}_merge" in t.config.get("description", "")]
    if not tasks:
        print("No merge task found.")
        return
    for t in tasks:
        print(f"  {t.config['description']}  →  {t.state}")


def main():
    parser = argparse.ArgumentParser(description="Merge quarterly weekly assets into annual")
    parser.add_argument("--year",  type=int, default=2025)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    ee = _init_ee()
    if args.check:
        check_status(ee, args.year)
    else:
        merge(args.year)


if __name__ == "__main__":
    main()
