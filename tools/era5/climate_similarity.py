"""
Climate-analog similarity — find (district, year) rows whose growing-season
climate most closely resembles a target (district, year), for a given
crop/duration.

Reads:
  - era5/stage_features/era5_stage_features_{year}_{duration}_{crop}_on{0,1,2}.csv
      (produced by build_stage_vectors.py — one row per district, per onset offset.
      onset offset = how many weeks past detected monsoon onset stage 1 is anchored.)

Scoring: NOT cosine similarity. Two rows "match" on a feature column (binary,
0/1) if they're within that column's tolerance (config.similarity_thresholds
— crop-specific, set in the crop JSON). The overall score is a weighted sum
of those binary matches — no geometric mean, no sigmoid. Per-column weights
come from config.similarity_weights (crop-specific JSON, default 1.0 for any
column not listed there) — currently all weights are 1.0 everywhere, so the
score is numerically a plain match count for now; how to set the weights
(e.g. higher for critical growth stages) is an open question for later.
Columns absent from similarity_thresholds don't participate and don't count
toward the total compared.

The source (target) row and the candidate pool can sit at different onset
offsets (--source-offset vs --target-offsets) — e.g. "does some district's
+1-week-delayed season resemble our on-time season elsewhere." Every result
is tagged with its offset so cross-offset matches stay interpretable.

Output is always a CSV (no console table) — named after the source by default:
    era5/similarity/{district}_{year}_on{source_offset}.csv

Usage:
    python -m tools.era5.climate_similarity --district Karimnagar --year 2025 \
        --config tools/era5/crops/rice_short_kharif.json
    # -> era5/similarity/Karimnagar_2025_on0.csv

    # Restrict candidate years/offsets, limit result count, custom output path
    python -m tools.era5.climate_similarity --district Karimnagar --year 2025 \
        --config tools/era5/crops/rice_short_kharif.json --years 2020,2021,2022 \
        --source-offset 0 --target-offsets 0,1 \
        --top-n 5 --out era5/similarity/karimnagar_2025_analogs.csv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

from .crop_config import CropConfig, load_config
from .aggregate import ERA5_DATA_DIR
from .suitability_vector import STAGE_FEATURES_DIR, load_stage_features

SIMILARITY_DIR = ERA5_DATA_DIR / "similarity"


def discover_years(config: CropConfig, onset_offset: int = 0) -> list[int]:
    """Find every year with a stage-features CSV for this crop/duration.
    All 3 onset offsets are always built together, so checking offset 0
    (the default) is enough to discover which years exist for any offset."""
    slug = f"{config.duration_class.lower()}_{config.crop.lower()}"
    pattern = re.compile(rf"era5_stage_features_(\d{{4}})_{re.escape(slug)}_on{onset_offset}\.csv$")
    years = []
    for path in STAGE_FEATURES_DIR.glob(f"era5_stage_features_*_{slug}_on{onset_offset}.csv"):
        m = pattern.match(path.name)
        if m:
            years.append(int(m.group(1)))
    return sorted(years)


def count_matches(row_a: dict, row_b: dict, config: CropConfig) -> tuple[float, float, list[str]]:
    """Returns (weighted_matched, weighted_compared, matched_feature_names).
    match(c) is still binary (0/1) — weight(c) just scales how much that
    binary match is worth. Weight defaults to 1.0 for any column not listed
    in config.similarity_weights."""
    matched = 0.0
    compared = 0.0
    names: list[str] = []
    for col, tolerance in config.similarity_thresholds.items():
        va, vb = row_a.get(col), row_b.get(col)
        if va is None or vb is None:
            continue
        weight = config.similarity_weights.get(col, 1.0)
        compared += weight
        if abs(va - vb) <= tolerance:
            matched += weight
            names.append(col)
    return matched, compared, names


def find_analogs(
    target_district: str,
    target_year: int,
    config: CropConfig,
    years: list[int],
    top_n: int = 10,
    source_offset: int = 0,
    target_offsets: list[int] = (0, 1, 2),
) -> list[dict]:
    """Score every (district, year, offset) != source against the source row.
    Source is read from source_offset; candidates are pooled across every
    offset in target_offsets. Returns top_n sorted by matched desc, then
    compared desc."""
    source_rows = load_stage_features(target_year, config, source_offset)
    source_row = source_rows.get(target_district)
    if source_row is None:
        print(f"ERROR: no stage-features row for district={target_district!r} "
              f"year={target_year} onset_offset={source_offset}.")
        sys.exit(1)

    # {(offset, year): {district: row}}
    by_offset_year = {
        (offset, year): load_stage_features(year, config, offset)
        for offset in target_offsets
        for year in years
    }

    results = []
    for (offset, year), rows in by_offset_year.items():
        for district, row in rows.items():
            if district == target_district and year == target_year and offset == source_offset:
                continue
            matched, compared, names = count_matches(source_row, row, config)
            results.append({
                "district": district,
                "year": year,
                "offset": offset,
                "matched": matched,
                "compared": compared,
                "matched_features": names,
            })

    results.sort(key=lambda r: (r["matched"], r["compared"]), reverse=True)
    return results[:top_n]


# ── CLI ────────────────────────────────────────────────────────────────────────

def write_csv(results: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["district", "year", "offset", "matched", "compared", "matched_features"])
        for r in results:
            writer.writerow([r["district"], r["year"], r["offset"], r["matched"], r["compared"],
                              "; ".join(r["matched_features"])])
    print(f"\nSaved {len(results)} rows -> {out_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Find (district, year) rows climatically similar to a target (district, year)"
    )
    parser.add_argument("--district", type=str, required=True, help="Target district")
    parser.add_argument("--year", type=int, required=True, help="Target year")
    parser.add_argument("--config", type=str, required=True,
                        help="Crop config JSON. E.g. tools/era5/crops/rice_short_kharif.json")
    parser.add_argument("--years", type=str, default=None,
                        help="Comma-separated candidate years. Default: every year with a "
                             "stage-features CSV for this crop/duration.")
    parser.add_argument("--source-offset", type=int, default=0,
                        help="Onset offset (0/1/2) the source/target row is read from.")
    parser.add_argument("--target-offsets", type=str, default="0,1,2",
                        help="Comma-separated onset offsets included in the candidate pool.")
    parser.add_argument("--top-n", type=int, default=10)
    parser.add_argument("--out", type=str, default=None, help="Optional CSV output path")
    args = parser.parse_args()

    config = load_config(args.config)

    if not config.similarity_thresholds:
        print(f"ERROR: {args.config} has no similarity_thresholds configured.")
        sys.exit(1)

    target_offsets = [int(o) for o in args.target_offsets.split(",")]
    years = [int(y) for y in args.years.split(",")] if args.years else discover_years(config, args.source_offset)
    if args.year not in years:
        years.append(args.year)

    print(f"\nConfig     : {args.config}")
    print(f"Crop       : {config.crop}  |  Duration: {config.duration_class} ({config.total_days}d)")
    print(f"Target     : {args.district}, {args.year}  (onset offset {args.source_offset})")
    print(f"Candidate years  : {years}")
    print(f"Candidate offsets: {target_offsets}")
    print(f"Features scored: {len(config.similarity_thresholds)}")

    results = find_analogs(
        args.district, args.year, config, years, top_n=args.top_n,
        source_offset=args.source_offset, target_offsets=target_offsets,
    )

    if args.out:
        out_path = Path(args.out)
    else:
        district_slug = args.district.replace(" ", "_")
        out_path = SIMILARITY_DIR / f"{district_slug}_{args.year}_on{args.source_offset}.csv"

    write_csv(results, out_path)


if __name__ == "__main__":
    main()
