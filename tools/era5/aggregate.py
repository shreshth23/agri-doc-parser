"""
Aggregate ERA5 daily district data into coarser time windows.

Modes:
  weekly  — 7-day ISO-week windows, one row per district per week
  stage   — paddy growth stage windows (uses paddy_stages.py)

Usage:
    python -m tools.era5.aggregate weekly --year 2025
    python -m tools.era5.aggregate stage --year 2025 --dtf 108 --dtm 138 \
        --sowing 2025-06-25 --district Karnal --state Haryana
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

ERA5_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "era5"
AGG_DIR       = ERA5_DATA_DIR / "aggregated"

CLIMATE_COLS = [
    "temp_mean_C", "temp_max_C", "temp_min_C", "dewpoint_C",
    "precipitation_mm", "pressure_hPa", "wind_speed_mps", "relative_humidity_pct",
    "solar_radiation_MJ_m2", "soil_moisture_m3m3", "pet_mm",
]

# Columns that should be summed over a window (not averaged)
SUM_COLS = {"precipitation_mm", "solar_radiation_MJ_m2", "pet_mm"}


def load_era5_daily(year: int, months: Optional[list[int]] = None) -> list[dict]:
    """Load ERA5 daily rows from CSV files for the given year/months."""
    rows = []
    for path in sorted(ERA5_DATA_DIR.glob(f"ERA5_{year}_*.csv")):
        try:
            m = int(path.stem.split("_")[-1])
        except ValueError:
            continue
        if months and m not in months:
            continue
        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if "temp_mean_C" not in (reader.fieldnames or []):
                continue
            for row in reader:
                try:
                    row["_date"] = date.fromisoformat(row["date"])
                except ValueError:
                    continue
                for col in CLIMATE_COLS:
                    try:
                        row[col] = float(row[col]) if row.get(col, "") != "" else None
                    except (ValueError, TypeError):
                        row[col] = None
                rows.append(row)
    return rows


def _agg_window(day_rows: list[dict]) -> dict:
    """Aggregate a list of daily rows into one summary dict."""
    result = {}
    for col in CLIMATE_COLS:
        vals = [r[col] for r in day_rows if r.get(col) is not None]
        if not vals:
            result[col] = None
            continue
        if col in SUM_COLS:
            result[col] = round(sum(vals), 3)        # total over window
        elif col == "temp_max_C":
            result[col] = round(max(vals), 3)        # hottest day in window
        elif col == "temp_min_C":
            result[col] = round(min(vals), 3)        # coldest day in window
        else:
            result[col] = round(sum(vals) / len(vals), 3)  # mean

    result["heat_stress_days"] = sum(1 for r in day_rows if (r.get("temp_max_C") or 0) > 35)
    result["cold_stress_days"] = sum(1 for r in day_rows if (r.get("temp_min_C") or 99) < 17)
    # Water deficit: total precip minus total PET (negative = water stressed)
    p_vals   = [r.get("precipitation_mm") for r in day_rows if r.get("precipitation_mm") is not None]
    pet_vals = [r.get("pet_mm")           for r in day_rows if r.get("pet_mm")           is not None]
    if p_vals and pet_vals:
        result["water_deficit_mm"] = round(sum(p_vals) - sum(pet_vals), 3)
    else:
        result["water_deficit_mm"] = None
    return result


def aggregate_weekly(year: int) -> Path:
    AGG_DIR.mkdir(parents=True, exist_ok=True)
    out_path = AGG_DIR / f"ERA5_{year}_weekly.csv"

    rows = load_era5_daily(year)
    if not rows:
        print(f"No ERA5 daily data found for {year} in {ERA5_DATA_DIR}")
        return out_path

    by_key: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        yr, wk, _ = row["_date"].isocalendar()
        by_key[(row["district"], row["state"], yr, wk)].append(row)

    out_rows = []
    for (district, state, wyr, wk), day_rows in sorted(by_key.items()):
        dates = [r["_date"] for r in day_rows]
        entry = {
            "year": wyr, "week": wk,
            "date_start": min(dates).isoformat(),
            "date_end":   max(dates).isoformat(),
            "district": district, "state": state,
            **_agg_window(day_rows),
        }
        out_rows.append(entry)

    fieldnames = ["year", "week", "date_start", "date_end", "district", "state",
                  *CLIMATE_COLS, "heat_stress_days", "cold_stress_days"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(out_rows)

    print(f"Weekly: {len(out_rows)} rows -> {out_path}")
    return out_path


def aggregate_stages(
    year: int,
    days_to_flowering: Optional[int] = None,
    days_to_maturity:  Optional[int] = None,
    sowing_date:       Optional[date] = None,
    district:          Optional[str]  = None,
    state:             Optional[str]  = None,
) -> list[dict]:
    """Aggregate ERA5 daily data into paddy growth stage windows."""
    from .paddy_stages import compute_stages, default_sowing_date

    ps = compute_stages(days_to_flowering, days_to_maturity)
    if sowing_date is None:
        sowing_date = default_sowing_date(year, state)
    cal = ps.to_calendar(sowing_date)

    # Determine which months to load
    months_needed: set[tuple[int, int]] = set()
    for entry in cal:
        d, e = date.fromisoformat(entry["date_start"]), date.fromisoformat(entry["date_end"])
        cur = date(d.year, d.month, 1)
        while cur <= e:
            months_needed.add((cur.year, cur.month))
            cur = date(cur.year + (cur.month // 12), cur.month % 12 + 1, 1)

    all_rows = []
    for yr, mo in months_needed:
        all_rows.extend(load_era5_daily(yr, months=[mo]))

    if district:
        dist_lower = district.lower().strip()
        all_rows = [r for r in all_rows if r["district"].lower().strip() == dist_lower]

    by_dist_date = {(r["district"], r["_date"]): r for r in all_rows}
    districts_list = sorted(set(r["district"] for r in all_rows)) if not district else [district]

    results = []
    for dist in districts_list:
        for entry in cal:
            d_start = date.fromisoformat(entry["date_start"])
            d_end   = date.fromisoformat(entry["date_end"])

            day_rows, cur = [], d_start
            while cur <= d_end:
                row = by_dist_date.get((dist, cur))
                if row:
                    day_rows.append(row)
                cur += timedelta(days=1)

            if not day_rows:
                continue

            results.append({
                "district":       dist,
                "state":          day_rows[0].get("state", ""),
                "duration_class": ps.duration_class.name,
                "stage_number":   entry["stage_number"],
                "stage_name":     entry["stage_name"],
                "phase":          entry["phase"],
                "date_start":     entry["date_start"],
                "date_end":       entry["date_end"],
                "duration_days":  entry["duration_days"],
                "days_covered":   len(day_rows),
                "critical_factor":entry["critical_factor"],
                **_agg_window(day_rows),
            })

    return results


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)

    wp = sub.add_parser("weekly")
    wp.add_argument("--year", type=int, default=2025)

    sp = sub.add_parser("stage")
    sp.add_argument("--year",     type=int, default=2025)
    sp.add_argument("--dtf",      type=int, default=None)
    sp.add_argument("--dtm",      type=int, default=None)
    sp.add_argument("--sowing",   type=str, default=None)
    sp.add_argument("--district", type=str, default=None)
    sp.add_argument("--state",    type=str, default=None)
    sp.add_argument("--out",      type=str, default=None)
    args = parser.parse_args()

    if args.mode == "weekly":
        aggregate_weekly(args.year)

    elif args.mode == "stage":
        sowing = date.fromisoformat(args.sowing) if args.sowing else None
        rows = aggregate_stages(
            year=args.year, days_to_flowering=args.dtf, days_to_maturity=args.dtm,
            sowing_date=sowing, district=args.district, state=args.state,
        )
        if not rows:
            print("No data. Make sure ERA5 CSVs cover the stage date range.")
            return

        AGG_DIR.mkdir(parents=True, exist_ok=True)
        out_path = Path(args.out) if args.out else (
            AGG_DIR / f"ERA5_{args.year}_stages_dtf{args.dtf}_dtm{args.dtm}.csv"
        )
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"Stage: {len(rows)} rows -> {out_path}")


if __name__ == "__main__":
    main()
