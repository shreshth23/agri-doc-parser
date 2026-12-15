"""
Step 2 — Aggregate daily ERA5 district assets into weekly GEE FeatureCollection assets.

Source: monthly daily assets (era5_soi_daily_{year}_{MM}) created by export_daily.py.
All computation stays in GEE — no local downloads.

Output: 4 quarterly assets — projects/agri-503112/assets/era5_soi_weekly_{year}_q{1-4}
Schema: one feature per (district × week)
Raw (10):    weekly_precip_mm, weekly_pet_mm, weekly_temp_mean/max/min_C,
             weekly_rh_pct, weekly_soil_moisture_m3m3, weekly_solar_MJ_m2,
             weekly_wind_speed_mps, weekly_pressure_hPa
Derived (9): water_balance_mm, mai, weekly_gdd, heat_stress_days, rainy_days,
             dry_days, longest_dry_spell, rainfall_intensity, heavy_rain_days

Usage:
    python -m tools.era5.export_weekly --year 2025
    python -m tools.era5.export_weekly --year 2025 --quarter 3
    python -m tools.era5.export_weekly --year 2025 --district Karimnagar
    python -m tools.era5.export_weekly --year 2025 --check
"""

from __future__ import annotations

import argparse
import sys

from .config import GEE_PROJECT, TASK_PREFIX, daily_asset_id, quarterly_weekly_asset_id, QUARTER_WEEKS, districts_fc

HEAVY_RAIN_THRESHOLD_MM = 50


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


# Months whose daily rows can carry one of the quarter's week numbers. The
# daily "week" is ee.Date.getRelative("week", "year") + 1 — Monday-based weeks
# that wrap across the year end: 1-3 Jan can be week 52/53 (so Q4 reads
# January) and 29-31 Dec can be week 1 (so Q1 reads December). Scanned from
# every era5_soi_daily asset, 2013-2025.
QUARTER_MONTHS = {
    1: [12, 1, 2, 3, 4],
    2: [3, 4, 5, 6, 7],
    3: [6, 7, 8, 9, 10],
    4: [1, 9, 10, 11, 12],
}


def quarter_months(q: int) -> list[int]:
    return QUARTER_MONTHS[q]


def _build_annual_fc(ee, year: int, months: list[int] | None = None):
    """Merge the monthly daily FCs (all 12, or just `months`) and add derived
    daily columns. Every week/district filter downstream scans this whole
    collection, so a quarter should pass only quarter_months(q)."""
    monthly = [
        ee.FeatureCollection(f"{daily_asset_id(year)}_{m:02d}")
        for m in (months or range(1, 13))
    ]
    annual_fc = ee.FeatureCollection(monthly).flatten()

    thr = HEAVY_RAIN_THRESHOLD_MM

    def _num(val):
        return ee.Number(ee.Algorithms.If(val, val, 0))

    def add_derived(f):
        t   = _num(f.get("temp_mean_C"))
        tx  = _num(f.get("temp_max_C"))
        p   = _num(f.get("precipitation_mm"))
        pet = _num(f.get("pet_mm"))
        return f.set({
            "gdd_day":        t.subtract(10).max(0),
            "heat_day":       tx.gt(35).toInt(),
            "rainy_day":      p.gte(1).toInt(),
            "dry_day":        p.lt(1).toInt(),
            "heavy_rain_day": p.gte(thr).toInt(),
            "wb_day":         p.subtract(pet),
        })

    return annual_fc.map(add_derived)


def _longest_run(ee, dry_list):
    """Max consecutive dry days via ee.List.iterate (O(n), single pass)."""
    init = ee.Dictionary({"max": 0, "cur": 0})

    def step(flag, state):
        state = ee.Dictionary(state)
        flag  = ee.Number(flag)
        cur   = state.getNumber("cur").add(1).multiply(flag)
        mx    = state.getNumber("max").max(cur)
        return ee.Dictionary({"max": mx, "cur": cur})

    return ee.Dictionary(ee.List(dry_list).iterate(step, init)).getNumber("max")


def _build_quarter_fc(ee, annual_fc, district_list, year: int, week_nums: list[int]):
    def build_week(week_num):
        week_fc    = annual_fc.filter(ee.Filter.eq("week", week_num))
        first_row  = week_fc.sort("date").first()
        week_start = ee.String(ee.Algorithms.If(first_row, first_row.get("date"), ""))

        def aggregate_district(district_feat):
            district_feat = ee.Feature(district_feat)
            rows  = week_fc.filter(
                ee.Filter.eq("ADM2_CODE", district_feat.get("ADM2_CODE"))
            )
            precip  = rows.aggregate_sum("precipitation_mm")
            pet_sum = rows.aggregate_sum("pet_mm")
            rainy   = rows.aggregate_sum("rainy_day")

            dry_flags = rows.sort("date").aggregate_array("dry_day")
            longest   = _longest_run(ee, dry_flags)

            intensity = (
                ee.Number(precip)
                  .divide(ee.Number(rainy).max(1))
                  .multiply(ee.Number(rainy).gt(0))
            )
            mai = ee.Number(precip).divide(ee.Number(pet_sum).abs().max(0.001))

            return district_feat.set({
                "year":                      year,
                "week_num":                  week_num,
                "week_start":                week_start,
                "weekly_precip_mm":          precip,
                "weekly_pet_mm":             pet_sum,
                "weekly_temp_mean_C":        rows.aggregate_mean("temp_mean_C"),
                "weekly_temp_max_C":         rows.aggregate_max("temp_max_C"),
                "weekly_temp_min_C":         rows.aggregate_min("temp_min_C"),
                "weekly_rh_pct":             rows.aggregate_mean("relative_humidity_pct"),
                "weekly_soil_moisture_m3m3": rows.aggregate_mean("soil_moisture_m3m3"),
                "weekly_solar_MJ_m2":        rows.aggregate_sum("solar_radiation_MJ_m2"),
                "weekly_wind_speed_mps":     rows.aggregate_mean("wind_speed_mps"),
                "weekly_pressure_hPa":       rows.aggregate_mean("pressure_hPa"),
                "water_balance_mm":          rows.aggregate_sum("wb_day"),
                "mai":                       mai,
                "weekly_gdd":                rows.aggregate_sum("gdd_day"),
                "heat_stress_days":          rows.aggregate_sum("heat_day"),
                "rainy_days":                rainy,
                "dry_days":                  rows.aggregate_sum("dry_day"),
                "longest_dry_spell":         longest,
                "rainfall_intensity":        intensity,
                "heavy_rain_days":           rows.aggregate_sum("heavy_rain_day"),
            })

        return ee.FeatureCollection(district_list.map(aggregate_district))

    weekly_fcs = [build_week(w) for w in week_nums]
    return ee.FeatureCollection(weekly_fcs).flatten()


def export_year(ee, year: int, quarters: list[int] | None = None,
                district: str | None = None):
    districts = districts_fc(ee)
    if district:
        districts = districts.filter(ee.Filter.eq("ADM2_NAME", district))
    n_d = districts.size().getInfo()
    district_list = districts.toList(n_d)

    target_quarters = quarters or [1, 2, 3, 4]

    print(f"\nSubmitting ERA5 weekly export tasks — {year}")
    for q in target_quarters:
        week_nums = QUARTER_WEEKS[q]
        annual_fc = _build_annual_fc(ee, year, quarter_months(q))
        q_fc      = _build_quarter_fc(ee, annual_fc, district_list, year, week_nums)
        asset_id  = quarterly_weekly_asset_id(year, q)
        task_desc = f"{TASK_PREFIX}_weekly_{year}_q{q}"
        if district:
            task_desc += f"_{district.replace(' ', '_')}"
            asset_id  += f"_{district.replace(' ', '_')}"

        task = ee.batch.Export.table.toAsset(
            collection=q_fc, description=task_desc, assetId=asset_id,
        )
        task.start()
        print(f"  Submitted: {task_desc}  →  weeks {week_nums[0]}–{week_nums[-1]}"
              f"  ({len(week_nums) * n_d} expected features)")

    print("\nMonitor: https://code.earthengine.google.com/tasks")


def check_status(ee, year: int):
    tasks = [t for t in ee.batch.Task.list()
             if f"{TASK_PREFIX}_weekly" in t.config.get("description", "")]
    if not tasks:
        print(f"No {TASK_PREFIX}_weekly tasks found.")
        return
    print(f"{'Task':<40} {'State'}")
    print("-" * 60)
    for t in tasks:
        print(f"  {t.config['description']:<38} {t.state}")


def main():
    parser = argparse.ArgumentParser(description="Aggregate daily ERA5 assets to weekly (quarterly)")
    parser.add_argument("--year",     type=int, default=2025)
    parser.add_argument("--quarter",  type=int, nargs="+", choices=[1, 2, 3, 4], metavar="Q",
                        help="Quarter(s) to export (default: all 4). E.g. --quarter 3 4")
    parser.add_argument("--district", type=str, default=None,
                        help="Test with a single district (e.g. Karimnagar). Much faster.")
    parser.add_argument("--check",    action="store_true")
    args = parser.parse_args()

    ee = _init_ee()
    if args.check:
        check_status(ee, args.year)
    else:
        export_year(ee, args.year, args.quarter, args.district)


if __name__ == "__main__":
    main()
