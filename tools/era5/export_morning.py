"""
Morning air temperature for every district and day, as a separate dataset.

The daily and weekly ERA5 files hold only the day's maximum, which comes around
13:00. Rice flowers open and close earlier than that, so a filter on heat at
anthesis needs the temperature at particular hours. This dataset keeps seven
readings per district per day, so any morning window can be chosen later
without a new export (tools/era5/build_anthesis.py picks the window).

ERA5-Land hourly values are instantaneous at the UTC hour, which is :30 in IST:
    02 UTC = 07:30 IST ... 08 UTC = 13:30 IST

Output assets: projects/agri-503112/assets/era5_soi_morning_{year}_{MM}
Local files:   era5/morning_soi/ERA5_morning_{year}.csv
Columns:       date, ADM1_NAME, ADM2_NAME, ADM2_CODE, t_0730 ... t_1330 (deg C, district mean)

Months default to June-December: every flowering window of the rice configs for
2021-2025 falls there, apart from 7 of 66,000 window edges in early January.

Usage:
    python -m tools.era5.export_morning --test             # 3 districts, August 2024
    python -m tools.era5.export_morning --test --download
    python -m tools.era5.export_morning --year 2024        # submit one task per month
    python -m tools.era5.export_morning --check
    python -m tools.era5.export_morning --year 2024 --download
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date

from .config import ASSET_ROOT, GEE_PROJECT, SCALE, TASK_PREFIX, _ERA5_DATA_DIR, districts_fc

HOURLY_COLLECTION = "ECMWF/ERA5_LAND/HOURLY"
MORNING_DIR = _ERA5_DATA_DIR / "morning_soi"
UTC_HOURS = {2: "t_0730", 3: "t_0830", 4: "t_0930", 5: "t_1030", 6: "t_1130", 7: "t_1230", 8: "t_1330"}
BANDS = list(UTC_HOURS.values())
ID_COLUMNS = ["date", "ADM1_NAME", "ADM2_NAME", "ADM2_CODE"]
DEFAULT_MONTHS = list(range(6, 13))
TEST_DISTRICTS = ["Bathinda", "Karimnagar", "Cuttack"]
TEST_YEAR, TEST_MONTH = 2024, 8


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


def _description(year: int, month: int, test: bool) -> str:
    return f"{TASK_PREFIX}_morning_{year}_{month:02d}" + ("_test" if test else "")


def _asset_id(year: int, month: int, test: bool) -> str:
    return f"{ASSET_ROOT}/{_description(year, month, test)}"


def _month_collection(ee, year: int, month: int, districts):
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)
    hourly = ee.ImageCollection(HOURLY_COLLECTION).select("temperature_2m")

    def day_fc(offset):
        day = ee.Date(start.isoformat()).advance(offset, "day")
        readings = [
            hourly.filterDate(day.advance(hour, "hour"), day.advance(hour + 1, "hour")).first()
            .subtract(273.15).rename(band)
            for hour, band in UTC_HOURS.items()
        ]
        reduced = ee.Image.cat(readings).reduceRegions(collection=districts, reducer=ee.Reducer.mean(), scale=SCALE)
        day_text = day.format("YYYY-MM-dd")
        # An asset feature must have a geometry, but each district's outline is about 1 MB
        # and is not needed again, so every row carries the same placeholder point.
        placeholder = ee.Geometry.Point([0, 0])
        return reduced.map(lambda f: ee.Feature(placeholder).copyProperties(f, ID_COLUMNS[1:] + BANDS).set("date", day_text))

    return ee.FeatureCollection(ee.List.sequence(0, (end - start).days - 1).map(day_fc)).flatten()


def submit(year: int, months: list[int], test: bool = False) -> None:
    ee = _init_ee()
    districts = districts_fc(ee)
    if test:
        districts = districts.filter(ee.Filter.inList("ADM2_NAME", TEST_DISTRICTS))
        print("Test districts found:", districts.aggregate_array("ADM2_NAME").getInfo())
    for month in months:
        task = ee.batch.Export.table.toAsset(
            collection=_month_collection(ee, year, month, districts),
            description=_description(year, month, test),
            assetId=_asset_id(year, month, test),
        )
        task.start()
        print("Submitted", _description(year, month, test))


def check() -> None:
    ee = _init_ee()
    rows = []
    for op in ee.data.listOperations():
        meta = op.get("metadata", {})
        if f"{TASK_PREFIX}_morning" in meta.get("description", ""):
            rows.append((meta.get("description"), meta.get("state"), meta.get("batchEecuUsageSeconds"),
                         op.get("error", {}).get("message", "")))
    for desc, state, eecu, error in sorted(rows):
        print(f"{desc:<40} {state:<12} EECU-s {eecu}  {error}")
    if not rows:
        print("No morning tasks found.")


def download(year: int, months: list[int], test: bool = False, batch: int = 3000) -> None:
    ee = _init_ee()
    records: list[dict] = []
    for month in months:
        fc = ee.FeatureCollection(_asset_id(year, month, test))
        size = fc.size().getInfo()
        for start in range(0, size, batch):
            records.extend(f["properties"] for f in ee.List(fc.toList(batch, start)).getInfo())
        print(f"  {_description(year, month, test)}: {size} rows")
    MORNING_DIR.mkdir(parents=True, exist_ok=True)
    path = MORNING_DIR / (f"ERA5_morning_{year}_test.csv" if test else f"ERA5_morning_{year}.csv")
    records.sort(key=lambda r: (r.get("date"), r.get("ADM2_CODE")))
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=ID_COLUMNS + BANDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)
    print(f"Saved {len(records)} rows to {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export hourly morning temperature per district and day")
    parser.add_argument("--year", type=int)
    parser.add_argument("--months", type=int, nargs="+", default=DEFAULT_MONTHS)
    parser.add_argument("--test", action="store_true", help=f"{TEST_DISTRICTS}, {TEST_YEAR}-{TEST_MONTH:02d} only")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if args.check:
        check()
        return
    year, months = (TEST_YEAR, [TEST_MONTH]) if args.test else (args.year, args.months)
    if year is None:
        parser.error("--year is required unless --test or --check is given")
    (download if args.download else submit)(year, months, test=args.test)


if __name__ == "__main__":
    main()
