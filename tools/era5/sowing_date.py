"""
Estimate Kharif paddy nursery sowing date from ERA5 district-level rainfall.

Monsoon onset heuristic (adapted from IMD criterion):
  - Scan ERA5 precipitation_mm daily values May–Aug
  - Monsoon is "established" on the first date where:
      5-day cumulative rainfall >= 20 mm  AND
      at least 3 of those 5 days had rainfall > 1 mm
  - Nursery sowing date = onset date + NURSERY_LAG days

Fallback: state-level calendar default (hardcoded below) when ERA5 data
          is not available for the district.

Sowing dates are crop-agnostic — the same monsoon onset date applies regardless
of whether the planted variety is Short / Medium / Long duration. The config JSON
files (crop_config.py) do not carry sowing parameters.

Usage:
    from tools.era5.sowing_date import estimate_sowing_date
    sowing, source = estimate_sowing_date(csv_paths, "Karnal", "Haryana", 2025)
"""

from __future__ import annotations

import csv
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

ERA5_DIR = Path(__file__).resolve().parent.parent.parent / "era5"

NURSERY_LAG              = 5
MONSOON_SCAN_START_MONTH = 5
MONSOON_SCAN_END_MONTH   = 8
ROLLING_DAYS             = 5
MIN_CUMULATIVE_MM        = 20.0
MIN_WET_DAYS             = 3
WET_DAY_FLOOR_MM         = 1.0

# State-level sowing calendar defaults (mid-point of transplanting window)
KHARIF_SOWING_WINDOWS: dict[str, tuple[str, str]] = {
    "Punjab/Haryana":           ("06-01", "06-20"),
    "UP/Bihar":                 ("06-10", "06-30"),
    "West Bengal":              ("05-15", "06-15"),
    "Odisha":                   ("06-01", "06-20"),
    "Chhattisgarh":             ("06-15", "07-05"),
    "Madhya Pradesh":           ("06-15", "07-05"),
    "Andhra Pradesh/Telangana": ("06-15", "07-10"),
    "Tamil Nadu":               ("06-15", "07-15"),
    "Karnataka":                ("06-15", "07-10"),
    "Maharashtra":              ("06-15", "07-15"),
    "Assam/NE":                 ("05-15", "06-15"),
    "default":                  ("06-15", "07-01"),
}


def _detect_monsoon_onset(daily_rain: list[tuple[date, float]]) -> Optional[date]:
    if len(daily_rain) < ROLLING_DAYS:
        return None
    for i in range(ROLLING_DAYS - 1, len(daily_rain)):
        window     = daily_rain[i - ROLLING_DAYS + 1 : i + 1]
        cumulative = sum(r for _, r in window)
        wet_days   = sum(1 for _, r in window if r > WET_DAY_FLOOR_MM)
        if cumulative >= MIN_CUMULATIVE_MM and wet_days >= MIN_WET_DAYS:
            return window[-1][0]
    return None


def _default_sowing_date(year: int, state: Optional[str] = None) -> date:
    state_lower = (state or "").lower()
    window_key  = "default"
    for key in KHARIF_SOWING_WINDOWS:
        if key == "default":
            continue
        if any(part.strip().lower() in state_lower for part in key.split("/")):
            window_key = key
            break
    start_str, end_str = KHARIF_SOWING_WINDOWS[window_key]
    sm, sd = map(int, start_str.split("-"))
    em, ed = map(int, end_str.split("-"))
    start = date(year, sm, sd)
    end   = date(year, em, ed)
    return start + (end - start) // 2


def estimate_sowing_date(
    era5_csv_paths: list[str | Path],
    district: str,
    state: str,
    year: int,
) -> tuple[date, str]:
    """
    Returns (sowing_date, source) where source is 'era5_monsoon' or 'state_default'.
    """
    daily_rain: list[tuple[date, float]] = []
    district_lower = district.lower().strip()

    for path in era5_csv_paths:
        path = Path(path)
        if not path.exists():
            continue
        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if "precipitation_mm" not in (reader.fieldnames or []):
                continue
            for row in reader:
                if row.get("district", "").lower().strip() != district_lower:
                    continue
                try:
                    d = date.fromisoformat(row["date"])
                except ValueError:
                    continue
                if d.year != year:
                    continue
                if not (MONSOON_SCAN_START_MONTH <= d.month <= MONSOON_SCAN_END_MONTH):
                    continue
                try:
                    rain = float(row["precipitation_mm"])
                except (ValueError, TypeError):
                    rain = 0.0
                daily_rain.append((d, rain))

    daily_rain.sort(key=lambda x: x[0])
    onset = _detect_monsoon_onset(daily_rain)

    if onset is not None:
        return onset + timedelta(days=NURSERY_LAG), "era5_monsoon"

    return _default_sowing_date(year, state), "state_default"


if __name__ == "__main__":
    csv_files = sorted(ERA5_DIR.glob("ERA5_*.csv"))
    district  = sys.argv[1] if len(sys.argv) > 1 else "Karnal"
    state     = sys.argv[2] if len(sys.argv) > 2 else "Haryana"
    year      = int(sys.argv[3]) if len(sys.argv) > 3 else 2025

    print(f"ERA5 files: {[f.name for f in csv_files]}")
    sowing, source = estimate_sowing_date(csv_files, district, state, year)
    print(f"Sowing date : {sowing}  (source: {source})")
