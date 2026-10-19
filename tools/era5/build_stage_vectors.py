"""
Step 4b — Build stage feature vectors from the local ERA5 weekly CSV.

One config JSON → one output CSV.
Run once per duration class (or crop) you want to compute.

For each district:
  1. Detect monsoon onset week from weekly precipitation
  2. Build 3 vectors per district, anchoring stage 1 at onset week + 0/+1/+2
     (ONSET_OFFSETS) — lets downstream comparisons see how sensitive stage
     timing is to exactly when sowing happened relative to onset
  3. Map stage day windows to week offsets (day // 7)
  4. Aggregate weekly ERA5 values for each stage window
  5. Write one output row per district, per offset

No MongoDB needed — output is per district. Variety matching happens downstream.

Output:
    era5/stage_features_soi/era5_stage_features_{year}_{duration}_{crop}_on0.csv  (onset week as-is)
    era5/stage_features_soi/era5_stage_features_{year}_{duration}_{crop}_on1.csv  (onset + 1 week)
    era5/stage_features_soi/era5_stage_features_{year}_{duration}_{crop}_on2.csv  (onset + 2 weeks)

Usage:
    python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_short_kharif.json
    python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_medium_kharif.json
    python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_long_kharif.json

    # Single district test
    python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_short_kharif.json --district Karimnagar
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path
from typing import Optional

from .crop_config import CropConfig, load_config
from .sowing_date import _default_sowing_date
from .config import WEEKLY_DIR, STAGE_FEATURES_DIR

# Simplified feature name → (weekly CSV column, aggregation method)
WEEKLY_FEATURE_AGG: dict[str, tuple[Optional[str], str]] = {
    "rainfall_mm":       ("weekly_precip_mm",          "sum"),
    "soil_moisture":     ("weekly_soil_moisture_m3m3",  "mean"),
    "temp_mean_C":       ("weekly_temp_mean_C",         "mean"),
    # weekly_temp_max_C is already the max of daily Tmax within the week
    # (export_weekly.py aggregate_max), so "max" over a stage's weeks is the
    # stage-window peak daily Tmax — what the heat-at-flowering rule needs
    # (s5_heat_stress_days only counts days above a baked-in 35C).
    "temp_max_C":        ("weekly_temp_max_C",          "max"),
    "water_balance_mm":  ("water_balance_mm",           "sum"),
    "GDD":               ("weekly_gdd",                 "sum"),
    "solar_MJ":          ("weekly_solar_MJ_m2",         "sum"),
    "heat_stress_days":  ("heat_stress_days",           "sum"),
    "relative_humidity": ("weekly_rh_pct",              "mean"),
    "warm_night_index":  (None,                         "sum"),  # not in weekly asset yet
}

MONSOON_PRECIP_MM  = 20.0
MONSOON_RAINY_DAYS = 3
MONSOON_WEEK_MIN   = 18   # ISO week ≈ early May
MONSOON_WEEK_MAX   = 36   # ISO week ≈ early September

# Week offsets applied to the detected monsoon onset week to anchor stage 1.
# Produces 3 comparable vectors per district: onset as-is, +1wk, +2wk.
ONSET_OFFSETS = [0, 1, 2]


# ── Weekly CSV loading ─────────────────────────────────────────────────────────

def load_weekly_csv(year: int) -> list[dict]:
    path = WEEKLY_DIR / f"ERA5_weekly_{year}.csv"
    if not path.exists():
        print(f"ERROR: {path} not found.")
        print(f"Run: python -m tools.era5.download_weekly --year {year}")
        sys.exit(1)

    str_cols = {"ADM1_NAME", "ADM2_NAME", "ADM2_CODE", "week_start"}
    rows: list[dict] = []
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            for col in reader.fieldnames or []:
                if col in str_cols:
                    continue
                v = row.get(col, "")
                try:
                    row[col] = float(v) if v not in ("", "null", "None") else None
                except (ValueError, TypeError):
                    row[col] = None
            if row.get("week_num") is not None:
                row["week_num"] = int(row["week_num"])
            rows.append(row)
    return rows


# ── Monsoon onset detection ────────────────────────────────────────────────────

def _monsoon_onset_week(district_weeks: list[dict], state: str, year: int) -> tuple[int, str]:
    """
    Return (ISO_week_num, source) for kharif sowing anchor.
    Onset = first week in scan window where precip >= 20mm AND rainy_days >= 3.
    Falls back to state-level calendar midpoint from sowing_date.py.
    """
    candidates = [
        w for w in district_weeks
        if w.get("week_num") is not None
        and MONSOON_WEEK_MIN <= w["week_num"] <= MONSOON_WEEK_MAX
        and (w.get("weekly_precip_mm") or 0.0) >= MONSOON_PRECIP_MM
        and (w.get("rainy_days") or 0.0) >= MONSOON_RAINY_DAYS
    ]
    if candidates:
        onset = min(candidates, key=lambda w: w["week_num"])["week_num"]
        return int(onset), "weekly_monsoon"

    default_date = _default_sowing_date(year, state)
    _, wk, _ = default_date.isocalendar()
    return wk, "state_default"


# ── Feature aggregation ────────────────────────────────────────────────────────

def _agg_stage(week_rows: list[dict], features: list[str]) -> dict:
    """Aggregate weekly rows for one stage window into simplified feature values."""
    result: dict = {}
    for feat in features:
        col, method = WEEKLY_FEATURE_AGG.get(feat, (None, "sum"))
        if col is None:
            result[feat] = None
            continue
        vals = [float(w[col]) for w in week_rows if w.get(col) is not None]
        if not vals:
            result[feat] = None
        elif method == "sum":
            result[feat] = round(sum(vals), 6)
        elif method == "max":
            result[feat] = round(max(vals), 6)
        else:
            result[feat] = round(sum(vals) / len(vals), 6)
    return result


# ── Per-district row builder ───────────────────────────────────────────────────

def build_district_row(
    adm1: str,
    adm2_code: str,
    adm2: str,
    district_weeks: list[dict],
    sowing_week: int,
    config: CropConfig,
    year: int,
    onset_offset: int = 0,
) -> dict:
    """Build one output row for a district using the given crop config.

    sowing_week is the stage-1 anchor already shifted by onset_offset weeks
    (see build_all) — onset_offset is recorded separately for provenance.
    """
    by_week: dict[int, dict] = {
        w["week_num"]: w
        for w in district_weeks
        if w.get("week_num") is not None
    }

    row: dict = {
        "ADM1_NAME":          adm1,
        "ADM2_CODE":          adm2_code,
        "ADM2_NAME":          adm2,
        "duration_class":     config.duration_class.lower(),
        "duration_days":      config.total_days,
        "onset_offset":       onset_offset,
        "monsoon_onset_week": sowing_week,
    }

    for stage in config.stages:
        wk_start  = stage.day_start // 7
        wk_end    = stage.day_end   // 7
        week_nums = set(range(sowing_week + wk_start, sowing_week + wk_end + 1))
        stage_rows = [by_week[wn] for wn in week_nums if wn in by_week]

        feats = _agg_stage(stage_rows, stage.features) if stage_rows else {f: None for f in stage.features}
        for feat in stage.features:
            row[f"{stage.slug}_{feat}"] = feats.get(feat)

    # Season-level aggregates (whole crop duration, not per-stage)
    season_wk_end   = config.total_days // 7
    season_wk_nums  = set(range(sowing_week, sowing_week + season_wk_end + 1))
    season_rows     = [by_week[wn] for wn in season_wk_nums if wn in by_week]

    season_simplified_feats = list(config.season_features.values())
    season_feats = (
        _agg_stage(season_rows, season_simplified_feats)
        if season_rows else {f: None for f in season_simplified_feats}
    )
    for out_col, simplified_feat in config.season_features.items():
        row[out_col] = season_feats.get(simplified_feat)

    row["year"] = year
    return row


# ── Main ──────────────────────────────────────────────────────────────────────

def build_all(
    year: int,
    config: CropConfig,
    district_filter: Optional[str] = None,
) -> dict[int, list[dict]]:
    """Returns {onset_offset: [row, ...]} — one row list per ONSET_OFFSETS entry."""
    print(f"Loading ERA5 weekly {year}...")
    all_weeks = load_weekly_csv(year)
    print(f"  {len(all_weeks)} weekly rows loaded.")

    # A handful of district names exist in more than one state (Bilaspur in
    # both Chhattisgarh and Himachal Pradesh, Aurangabad in both Bihar and
    # Maharashtra, ...). Grouping weekly rows by bare ADM2_NAME would silently
    # interleave two unrelated districts' climate weeks into one meaningless
    # blended record — e.g. by_week[week_num] would nondeterministically keep
    # whichever state's row for that week happened to be read last. Detect
    # those up front and disambiguate the *output* district name with its
    # state ("Bilaspur (Chhattisgarh)") so downstream consumers — which all
    # already treat district names as opaque strings keyed off this CSV's
    # ADM2_NAME column — see two separate, correct districts instead of one
    # corrupted one. Unambiguous districts (the other 560+) are untouched.
    states_by_name: dict[str, set[str]] = defaultdict(set)
    for w in all_weeks:
        adm2 = (w.get("ADM2_NAME") or "").strip()
        adm1 = (w.get("ADM1_NAME") or "").strip()
        if adm2 and adm1:
            states_by_name[adm2].add(adm1)
    ambiguous_names = {name for name, states in states_by_name.items() if len(states) > 1}
    if ambiguous_names:
        print(f"  {len(ambiguous_names)} district name(s) span multiple states — "
              f"disambiguating by state: {', '.join(sorted(ambiguous_names))}")

    def output_name(adm1: str, adm2: str) -> str:
        return f"{adm2} ({adm1})" if adm2 in ambiguous_names else adm2

    by_district: dict[str, list[dict]] = defaultdict(list)
    district_meta: dict[str, tuple[str, str, str]] = {}
    for w in all_weeks:
        adm2      = (w.get("ADM2_NAME") or "").strip()
        adm1      = (w.get("ADM1_NAME") or "").strip()
        adm2_code = str(w.get("ADM2_CODE") or "").strip()
        if not adm2:
            continue
        key = output_name(adm1, adm2)
        by_district[key].append(w)
        if key not in district_meta:
            district_meta[key] = (adm1, adm2_code, key)

    districts = sorted(by_district.keys())
    if district_filter:
        districts = [d for d in districts if d.lower() == district_filter.lower()]

    print(f"  {len(districts)} districts × {config.duration_class} ({config.total_days}d) "
          f"× {len(ONSET_OFFSETS)} onset offsets")

    results: dict[int, list[dict]] = {offset: [] for offset in ONSET_OFFSETS}
    for key in districts:
        adm1, adm2_code, out_name = district_meta[key]
        d_weeks = by_district[key]
        base_sowing_wk, _ = _monsoon_onset_week(d_weeks, adm1, year)
        for offset in ONSET_OFFSETS:
            row = build_district_row(
                adm1, adm2_code, out_name, d_weeks, base_sowing_wk + offset,
                config, year, onset_offset=offset,
            )
            results[offset].append(row)

    return results


def save(rows: list[dict], year: int, config: CropConfig, onset_offset: int) -> Path:
    STAGE_FEATURES_DIR.mkdir(parents=True, exist_ok=True)
    slug = f"{config.duration_class.lower()}_{config.crop.lower()}"
    out_path = STAGE_FEATURES_DIR / f"era5_stage_features_{year}_{slug}_on{onset_offset}.csv"

    if not rows:
        print("No rows to save.")
        return out_path

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    print(f"Saved {len(rows)} rows → {out_path}")
    return out_path


# ── CLI ────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Build ERA5 stage feature CSV from weekly data + one crop config"
    )
    parser.add_argument("--year",     type=int, required=True)
    parser.add_argument("--config",   type=str, required=True,
                        help="Path to crop config JSON. E.g. tools/era5/crops/rice_short_kharif.json")
    parser.add_argument("--district", type=str, default=None,
                        help="Limit to one district for testing")
    args = parser.parse_args()

    config = load_config(args.config)

    print(f"\nConfig  : {args.config}")
    print(f"Crop    : {config.crop}  |  Duration: {config.duration_class} ({config.total_days}d)")
    print(f"Stages  : {len(config.stages)}  |  Features: {len(config.all_feature_cols)}")
    print(f"{'District filter: ' + args.district if args.district else 'All districts'}\n")

    rows_by_offset = build_all(args.year, config, district_filter=args.district)

    if not any(rows_by_offset.values()):
        print("No rows built. Check ERA5_weekly_{year}.csv exists.")
        sys.exit(0)

    for offset in ONSET_OFFSETS:
        save(rows_by_offset[offset], args.year, config, onset_offset=offset)


if __name__ == "__main__":
    main()
