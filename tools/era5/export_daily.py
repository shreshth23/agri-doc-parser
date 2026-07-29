"""
Step 1 — Export ERA5-Land daily climate data for all Indian districts as a
GEE FeatureCollection asset. All computation happens inside GEE.
One export task is submitted per month; GEE runs them in parallel.

Output assets: projects/agri-503112/assets/era5_daily_{year}_{MM}
Schema:        one feature per (district × day)
Properties:    date, year, month, week, state, district, district_code
               + 11 ERA5 climate bands (unit-converted)

Usage:
    python -m tools.era5.export_daily --year 2025 --months 5 6 7 8 9 10 11
    python -m tools.era5.export_daily --year 2025
    python -m tools.era5.export_daily --year 2025 --check
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from .config import GEE_PROJECT, ERA5_COLLECTION, DISTRICTS_FC, INDIA_FILTER, SCALE, daily_asset_id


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


def _export_month(ee, year: int, month: int, districts) -> str:
    start_day = date(year, month, 1)
    end_month = month % 12 + 1
    end_year  = year + (1 if month == 12 else 0)
    end_day   = date(end_year, end_month, 1)

    def day_fc(day_offset):
        day   = ee.Date(start_day.isoformat()).advance(day_offset, "day")
        start = day.format("YYYY-MM-dd")
        end   = day.advance(1, "day").format("YYYY-MM-dd")

        img = ee.ImageCollection(ERA5_COLLECTION).filterDate(start, end).first()

        t_mean   = img.select("temperature_2m").subtract(273.15).rename("temp_mean_C")
        t_max    = img.select("temperature_2m_max").subtract(273.15).rename("temp_max_C")
        t_min    = img.select("temperature_2m_min").subtract(273.15).rename("temp_min_C")
        dew      = img.select("dewpoint_temperature_2m").subtract(273.15).rename("dewpoint_C")
        rain     = img.select("total_precipitation_sum").multiply(1000).rename("precipitation_mm")
        u        = img.select("u_component_of_wind_10m")
        v        = img.select("v_component_of_wind_10m")
        wind     = u.pow(2).add(v.pow(2)).sqrt().rename("wind_speed_mps")
        rh       = dew.expression(
            "100*exp((17.625*Td)/(243.04+Td))/exp((17.625*T)/(243.04+T))",
            {"Td": dew, "T": t_mean}
        ).clamp(0, 100).rename("relative_humidity_pct")
        pressure = img.select("surface_pressure").divide(100).rename("pressure_hPa")
        solar    = img.select("surface_solar_radiation_downwards_sum").divide(1e6).rename("solar_radiation_MJ_m2")
        soil     = img.select("volumetric_soil_water_layer_1").rename("soil_moisture_m3m3")
        pet      = img.select("potential_evaporation_sum").multiply(-1000).rename("pet_mm")

        composite = ee.Image.cat([t_mean, t_max, t_min, dew, rain, wind,
                                   rh, pressure, solar, soil, pet])

        fc   = composite.reduceRegions(
            collection=districts, reducer=ee.Reducer.mean(), scale=SCALE
        )
        week = day.getRelative("week", "year").add(1)
        return fc.map(lambda f: f.set({
            "date":        start,
            "year":        year,
            "month":       month,
            "week":        week,
            "day_of_year": day.getRelative("day", "year").add(1),
        }))

    n_days     = (end_day - start_day).days
    day_offsets = ee.List.sequence(0, n_days - 1)
    monthly_fc  = ee.FeatureCollection(day_offsets.map(day_fc)).flatten()

    task_desc = f"era5_daily_{year}_{month:02d}"
    asset_id  = f"{daily_asset_id(year)}_{month:02d}"

    task = ee.batch.Export.table.toAsset(
        collection=monthly_fc,
        description=task_desc,
        assetId=asset_id,
    )
    task.start()
    return task_desc


def export_year(year: int, months: list[int] | None = None):
    ee = _init_ee()
    districts = (
        ee.FeatureCollection(DISTRICTS_FC)
          .filter(ee.Filter.eq(*INDIA_FILTER))
          .select(["ADM1_NAME", "ADM2_NAME", "ADM2_CODE"])
    )
    target_months = months or list(range(1, 13))

    print(f"\nSubmitting ERA5 daily export tasks — {year}")
    print(f"Output asset base: {daily_asset_id(year)}_MM\n")
    for m in target_months:
        desc = _export_month(ee, year, m, districts)
        print(f"  Submitted: {desc}")
    print(f"\n{len(target_months)} task(s) submitted.")
    print("Monitor: https://code.earthengine.google.com/tasks")


def check_status():
    ee = _init_ee()
    tasks = [t for t in ee.batch.Task.list()
             if "era5_daily" in t.config.get("description", "")]
    if not tasks:
        print("No era5_daily tasks found.")
        return
    print(f"{'Task':<35} {'State'}")
    print("-" * 55)
    for t in tasks:
        print(f"  {t.config['description']:<33} {t.state}")


def main():
    parser = argparse.ArgumentParser(description="Export ERA5 daily data to GEE asset")
    parser.add_argument("--year",   type=int, default=2025)
    parser.add_argument("--months", type=int, nargs="+", metavar="M",
                        help="Months to export (default: all 12). E.g. --months 5 6 7 8 9 10 11")
    parser.add_argument("--check",  action="store_true",
                        help="Check status of running export tasks")
    args = parser.parse_args()

    if args.check:
        check_status()
    else:
        export_year(args.year, args.months)


if __name__ == "__main__":
    main()
