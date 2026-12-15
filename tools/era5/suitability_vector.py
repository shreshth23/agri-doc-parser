"""
Step 5 — Build suitability vectors by joining stage features with MongoDB varieties.

Reads:
  - era5/stage_features/era5_stage_features_{year}_{duration}_{crop}.csv
      (produced by build_stage_vectors.py — one row per district)
  - MongoDB varieties collection (localhost:27017)
      filtered by crop regex and duration class from config

For each variety that matches the duration class:
  - Looks up each of its suitability districts in the stage features CSV
  - Emits one output row per (variety × district)

Duration matching uses DTF / DTM / maturity text exactly as in crop_config.py.

Output:
    era5/crop_vectors/suitability_vectors_{year}_{duration}_{crop}.csv
    era5/crop_vectors/suitability_vectors_{year}_{duration}_{crop}_normalized.csv

Usage:
    python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_short_kharif.json
    python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_medium_kharif.json
    python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_long_kharif.json

    # Test — single district only
    python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_short_kharif.json --district Karimnagar
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path
from typing import Optional

from .crop_config import CropConfig, load_config, classify_duration
from .aggregate import ERA5_DATA_DIR
from .config import STAGE_FEATURES_DIR  # era5/stage_features_soi (SOI districts); era5/stage_features holds the old GAUL run
CROP_VECTORS_DIR = ERA5_DATA_DIR / "crop_vectors"

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
DB_NAME   = "agri_db"

# Columns written before the stage feature columns
IDENTITY_COLS = [
    "variety_id", "denomination", "crop", "duration_class",
    "district", "state", "year", "sowing_week",
    "days_to_flowering", "days_to_maturity",
]


# ── Stage features CSV loader ──────────────────────────────────────────────────

# Keyed by (year, onset_offset, crop, duration_class) — these CSVs don't change
# within a process's lifetime, so repeated calls (e.g. scoring one source
# district against every other district) reuse the parsed result instead of
# re-reading the same file from disk hundreds of times.
_stage_features_cache: dict[tuple, dict[str, dict]] = {}


def load_stage_features(year: int, config: CropConfig, onset_offset: int = 0) -> dict[str, dict]:
    """
    Load era5_stage_features_{year}_{duration}_{crop}_on{onset_offset}.csv.
    Returns dict keyed by district name (ADM2_NAME) → row dict. Cached per
    (year, onset_offset, crop, duration_class) — see _stage_features_cache.
    """
    cache_key = (year, onset_offset, config.crop, config.duration_class)
    cached = _stage_features_cache.get(cache_key)
    if cached is not None:
        return cached

    slug     = f"{config.duration_class.lower()}_{config.crop.lower()}"
    csv_path = STAGE_FEATURES_DIR / f"era5_stage_features_{year}_{slug}_on{onset_offset}.csv"

    if not csv_path.exists():
        print(f"ERROR: {csv_path} not found.")
        print(f"Run: python -m tools.era5.build_stage_vectors "
              f"--year {year} --config <path_to_{slug}.json>")
        sys.exit(1)

    by_district: dict[str, dict] = {}
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            dist = (row.get("ADM2_NAME") or "").strip()
            if dist:
                # Coerce numeric columns
                for col, val in row.items():
                    if col in ("ADM1_NAME", "ADM2_NAME", "ADM2_CODE",
                               "duration_class", "week_start"):
                        continue
                    try:
                        row[col] = float(val) if val not in ("", "null", "None") else None
                    except (ValueError, TypeError):
                        row[col] = None
                by_district[dist] = row

    print(f"  {len(by_district)} districts loaded from {csv_path.name}")
    _stage_features_cache[cache_key] = by_district
    return by_district


# ── Vector builder ─────────────────────────────────────────────────────────────

def build_all(
    year: int,
    config: CropConfig,
    stage_features: dict[str, dict],
    district_filter: Optional[str] = None,
    mongo_uri: str = MONGO_URI,
    db_name:   str = DB_NAME,
) -> list[dict]:
    """
    Join MongoDB varieties with district stage features.
    One output row per (variety × suitability district).
    """
    try:
        from pymongo import MongoClient
        client = MongoClient(mongo_uri, serverSelectionTimeoutMS=8000)
        client.admin.command("ping")
        col = client[db_name]["varieties"]
    except Exception as exc:
        print(f"ERROR: Cannot connect to MongoDB at {mongo_uri}: {exc}")
        sys.exit(1)

    query: dict = {"crop_name": {"$regex": config.mongodb_crop_regex, "$options": "i"}}
    if config.season:
        query["season"] = {"$regex": config.season, "$options": "i"}

    varieties = list(col.find(query))
    print(f"  {len(varieties)} {config.crop.title()} ({config.season}) varieties found in MongoDB.")

    # Stage feature column names (s1_rainfall_mm, …)
    stage_cols = config.all_feature_cols

    results: list[dict] = []
    skipped_no_dtx      = 0
    skipped_wrong_dur   = 0
    dur_counts: dict[str, int] = {}

    # Counters for matching-duration varieties only
    match_no_district   = 0   # matched duration but no suitability districts in MongoDB
    match_all_missing   = 0   # had districts but none found in stage features CSV
    match_part_missing  = 0   # had some districts missing from stage features CSV
    match_built         = 0   # produced at least one vector row
    total_stage_missing = 0   # individual district lookups that failed

    for variety in varieties:
        ag           = variety.get("agronomic_attributes") or {}
        dtf          = ag.get("days_to_flowering")
        dtm          = ag.get("days_to_maturity")
        maturity_txt = variety.get("maturity")

        dc = classify_duration(dtf, dtm, maturity_txt)
        dur_counts[dc or "unknown"] = dur_counts.get(dc or "unknown", 0) + 1

        if dc is None:
            skipped_no_dtx += 1
            continue
        if dc != config.duration_class:
            skipped_wrong_dur += 1
            continue

        suit_districts = variety.get("districts") or []
        if not suit_districts:
            match_no_district += 1
            continue

        built_this = 0
        missing_this = 0

        for dist_entry in suit_districts:
            district = dist_entry.strip() if isinstance(dist_entry, str) else str(dist_entry)

            if district_filter and district.lower() != district_filter.lower():
                continue

            stage_row = stage_features.get(district)
            if stage_row is None:
                missing_this += 1
                total_stage_missing += 1
                continue

            row: dict = {
                "variety_id":        str(variety.get("_id", "")),
                "denomination":      variety.get("denomination", ""),
                "crop":              variety.get("crop_name", ""),
                "duration_class":    config.duration_class,
                "district":          district,
                "state":             stage_row.get("ADM1_NAME", ""),
                "year":              year,
                "sowing_week":       stage_row.get("monsoon_onset_week"),
                "days_to_flowering": dtf,
                "days_to_maturity":  dtm,
            }

            for col in stage_cols:
                row[col] = stage_row.get(col)

            results.append(row)
            built_this += 1

        if built_this == 0:
            match_all_missing += 1
        else:
            match_built += 1
            if missing_this > 0:
                match_part_missing += 1

    matched_total = match_no_district + match_all_missing + match_built
    print(f"\n  Duration breakdown across all {len(varieties)} varieties:")
    for dur, cnt in sorted(dur_counts.items()):
        marker = " ← this config" if dur == config.duration_class else ""
        print(f"    {dur:<10} {cnt}{marker}")

    print(f"\n  Of {matched_total} {config.duration_class} varieties:")
    print(f"    {match_no_district:<4} have no suitability districts in MongoDB")
    print(f"    {match_all_missing:<4} had districts but none matched the stage features CSV")
    print(f"    {match_part_missing:<4} had some districts missing from stage features CSV (partial)")
    print(f"    {match_built:<4} produced vectors  →  {len(results)} total rows")

    if total_stage_missing:
        print(f"\n  ({total_stage_missing} individual district lookups failed — "
              f"district name mismatch between MongoDB and GEE asset)")

    if skipped_no_dtx:
        print(f"\n  Also skipped: {skipped_no_dtx} varieties with no DTF/DTM/maturity "
              f"(unclassifiable duration)")
    return results


# ── Normalization ──────────────────────────────────────────────────────────────

def normalize_vectors(vectors: list[dict], feat_cols: list[str]) -> list[dict]:
    """Min-max scale all stage feature columns to [0, 1] using in-corpus range."""
    if not vectors:
        return []

    col_min: dict[str, float] = {}
    col_max: dict[str, float] = {}
    for col in feat_cols:
        vals = [v[col] for v in vectors if v.get(col) is not None]
        if vals:
            col_min[col] = min(vals)
            col_max[col] = max(vals)

    normed = []
    for vec in vectors:
        row = {k: vec[k] for k in IDENTITY_COLS if k in vec}
        for col in feat_cols:
            val     = vec.get(col)
            lo, hi  = col_min.get(col), col_max.get(col)
            if val is None or lo is None or hi is None or hi == lo:
                row[col] = None
            else:
                row[col] = round((val - lo) / (hi - lo), 6)
        normed.append(row)
    return normed


# ── Save ───────────────────────────────────────────────────────────────────────

def save_vectors(vectors: list[dict], year: int, config: CropConfig) -> tuple[Path, Path]:
    CROP_VECTORS_DIR.mkdir(parents=True, exist_ok=True)
    slug      = f"{config.duration_class.lower()}_{config.crop.lower()}"
    raw_path  = CROP_VECTORS_DIR / f"suitability_vectors_{year}_{slug}.csv"
    norm_path = CROP_VECTORS_DIR / f"suitability_vectors_{year}_{slug}_normalized.csv"

    feat_cols = config.all_feature_cols
    all_cols  = IDENTITY_COLS + feat_cols
    cols      = [c for c in all_cols if c in (vectors[0] if vectors else {})]

    def _write(rows, path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    _write(vectors, raw_path)
    print(f"Saved {len(vectors)} rows → {raw_path}")

    normed = normalize_vectors(vectors, feat_cols)
    _write(normed, norm_path)
    print(f"Saved normalized  → {norm_path}")

    return raw_path, norm_path


# ── CLI ────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Join stage feature CSV with MongoDB varieties → suitability vectors"
    )
    parser.add_argument("--year",      type=int, required=True)
    parser.add_argument("--config",    type=str, required=True,
                        help="Crop config JSON. E.g. tools/era5/crops/rice_short_kharif.json")
    parser.add_argument("--district",  type=str, default=None,
                        help="Limit to one district for testing")
    parser.add_argument("--mongo-uri", type=str, default=MONGO_URI)
    args = parser.parse_args()

    config = load_config(args.config)

    print(f"\nConfig     : {args.config}")
    print(f"Crop       : {config.crop}  |  Duration: {config.duration_class} ({config.total_days}d)")
    print(f"MongoDB    : {args.mongo_uri}/{DB_NAME}")
    print(f"{'District filter: ' + args.district if args.district else 'All districts'}\n")

    print("Loading stage features CSV...")
    stage_features = load_stage_features(args.year, config)

    print("Joining with MongoDB varieties...")
    vectors = build_all(
        year=args.year,
        config=config,
        stage_features=stage_features,
        district_filter=args.district,
        mongo_uri=args.mongo_uri,
    )

    if not vectors:
        print("No vectors built. Check stage features CSV exists and MongoDB has matching varieties.")
        sys.exit(0)

    print(f"\nBuilt {len(vectors)} vectors.")
    save_vectors(vectors, args.year, config)

    print("\nSample (first row):")
    v = vectors[0]
    for k in IDENTITY_COLS:
        print(f"  {k:<22} {v.get(k)}")
    print(f"  {'...':<22} ({len(config.all_feature_cols)} stage feature columns)")


if __name__ == "__main__":
    main()
