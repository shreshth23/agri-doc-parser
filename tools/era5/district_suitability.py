"""
District-to-district crop suitability — "is district Y suitable for the crop
known to grow well in district X?", scored across a window of years rather
than a single noisy year-to-year comparison.

Built on climate_similarity.py's per-vector-pair scoring (count_matches),
reused unchanged here — this module adds the multi-year aggregation on top.

Methodology:
  - SOURCE = the district where the crop/variety is already known to succeed,
    referenced to some year (e.g. a variety filed/known-suitable in 2018).
    Source vectors = that district's stage-feature vectors for the
    `source_window` years immediately BEFORE the reference year
    (reference_year=2018, window=5 -> years 2013..2017), x 3 onset offsets
    each -> up to 15 source vectors. This is "the climate history the crop
    is already proven under."
  - TARGET = a candidate district being evaluated for suitability now.
    Target vectors = that district's stage-feature vectors for the most
    recent `target_window` years of AVAILABLE data (not the real-world
    calendar year — ERA5 processing lags behind), x 3 offsets -> up to 15
    target vectors. This is "the climate the candidate district actually has
    today."
  - Every source vector is compared against every target vector
    (up to 15 x 15 = 225 pairs) using climate_similarity.count_matches,
    converted to a percentage (matched/compared x 100). A pair counts as a
    "match" if that percentage >= --threshold. Pairs where compared=0 (no
    comparable features on either side) are excluded from the pair count
    entirely, not counted as a non-match, so missing data doesn't silently
    deflate the score. This shared pairwise matrix (compute_pair_matrix) is
    then aggregated into a district score by whichever method is selected
    (--method, SCORE_FUNCS):
      - "count" (default, v1 shipped) — matched_pairs / total_pairs. Every
        pair is equally-weighted evidence.
      - "coverage" — existential: a target vector counts as covered if AT
        LEAST ONE source vector matches it. score = fraction of target
        vectors covered, plus a strict fully_covered flag (every target
        vector covered). A target vector with zero matches has no
        historical precedent in the source's proven climate.
      - "symmetric" — coverage checked in BOTH directions: forward (every
        target vector has >=1 matching source) AND backward (every SOURCE
        vector has >=1 matching target — catches a target that's
        climatically narrow and only lines up with a sliver of the source's
        historical range). combined_pct = min(forward, backward).
    Ranking many candidate target districts by whichever score answers
    "which Y is most suitable for this X" directly.

Reads the same era5/stage_features/*_on{0,1,2}.csv files as
climate_similarity.py. No MongoDB — the reference year is passed in by the
caller (e.g. read from a variety's filing_date elsewhere), this module only
does climate-vector comparison.

Usage:
    # Rank every district in India by suitability for what X grows (as of a 2018 reference)
    python -m tools.era5.district_suitability --source-district Karimnagar --reference-year 2018 \
        --config tools/era5/crops/rice_short_kharif.json
    # -> era5/similarity/Karimnagar_ref2018_count_suitability.csv

    # Same, but with the existential coverage method
    python -m tools.era5.district_suitability --source-district Karimnagar --reference-year 2018 \
        --config tools/era5/crops/rice_short_kharif.json --method coverage

    # Score one specific candidate district instead of ranking all
    python -m tools.era5.district_suitability --source-district Karimnagar --reference-year 2018 \
        --config tools/era5/crops/rice_short_kharif.json --target-district Nizamabad
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from .climate_similarity import SIMILARITY_DIR, count_matches, discover_years
from .crop_config import CropConfig, load_config
from .suitability_vector import load_stage_features

ONSET_OFFSETS = (0, 1, 2)
DEFAULT_THRESHOLD = 70.0


def collect_vectors(
    district: str, years: list[int], config: CropConfig,
    available_years: set[int] | None = None,
) -> list[dict]:
    """All (year, offset) stage-feature rows found for one district.
    Years outside the available data range are silently skipped rather than
    erroring — a requested window (e.g. 5 years before an old reference
    year) commonly won't fully overlap what's actually been downloaded.
    Pass available_years (from discover_years) when calling this in a loop —
    computing it fresh per call means re-scanning the data directory every
    time, which adds up fast when ranking hundreds of candidate districts."""
    available = available_years if available_years is not None else set(discover_years(config))
    vectors = []
    for year in years:
        if year not in available:
            continue
        for offset in ONSET_OFFSETS:
            rows = load_stage_features(year, config, offset)
            row = rows.get(district)
            if row is not None:
                vectors.append({"year": year, "offset": offset, "row": row})
    return vectors


def all_districts(years: list[int], config: CropConfig) -> set[str]:
    """Union of every district name appearing across the given years/offsets."""
    districts: set[str] = set()
    for year in years:
        for offset in ONSET_OFFSETS:
            districts.update(load_stage_features(year, config, offset).keys())
    return districts


def district_codes(years: list[int], config: CropConfig) -> dict[str, int]:
    """{district name: ADM2_CODE} from the stage-features CSVs of the given
    years. Names are the dataset's own (state-qualified when ambiguous, e.g.
    "Bilaspur (Chhattisgarh)"), so this is how a ranked row is joined to data
    keyed by district code."""
    codes: dict[str, int] = {}
    for year in years:
        for offset in ONSET_OFFSETS:
            for name, row in load_stage_features(year, config, offset).items():
                code = str(row.get("ADM2_CODE") or "").strip()
                if code and name not in codes:
                    codes[name] = int(float(code))
    return codes


def pairwise_detail(
    source_vectors: list[dict],
    target_vectors: list[dict],
    config: CropConfig,
    threshold: float,
    method: str = "count",
) -> dict:
    """Full per-pair and per-feature breakdown for one source-target district
    comparison — powers the UI's heatmap/detail panel. Keeps every individual
    pair's score (not just the aggregate) and tallies each feature's own
    match rate across all pairs, so you can see which climate variables are
    actually driving (or hurting) the match, not just the final percentage.
    The aggregate stats (score_pct, coverage_pct, combined_pct, ...) are
    whichever SCORE_FUNCS[method] produces from the same matrix cells this
    function already builds — no duplicated aggregation logic."""
    matrix = []
    feature_matched = {c: 0 for c in config.similarity_thresholds}
    feature_compared = {c: 0 for c in config.similarity_thresholds}

    for sv in source_vectors:
        row = []
        for tv in target_vectors:
            matched = 0.0
            compared = 0.0
            for col, tolerance in config.similarity_thresholds.items():
                va, vb = sv["row"].get(col), tv["row"].get(col)
                if va is None or vb is None:
                    continue
                weight = config.similarity_weights.get(col, 1.0)
                compared += weight
                feature_compared[col] += 1
                if abs(va - vb) <= tolerance:
                    matched += weight
                    feature_matched[col] += 1
            pct = round(100 * matched / compared, 2) if compared else None
            row.append({"score_pct": pct, "is_match": compared > 0 and pct >= threshold})
        matrix.append(row)

    feature_rates = [
        {
            "feature": col,
            "matched": feature_matched[col],
            "compared": feature_compared[col],
            "rate_pct": round(100 * feature_matched[col] / feature_compared[col], 1)
                        if feature_compared[col] else 0.0,
        }
        for col in config.similarity_thresholds
    ]
    feature_rates.sort(key=lambda r: r["rate_pct"], reverse=True)

    score = SCORE_FUNCS[method](matrix)
    return {"matrix": matrix, "feature_rates": feature_rates, **score}


def compute_pair_matrix(
    source_vectors: list[dict],
    target_vectors: list[dict],
    config: CropConfig,
    threshold: float,
) -> list[list[dict]]:
    """One count_matches call per pair (rows=source, cols=target). Each cell:
    {"score_pct": float|None, "is_match": bool} — score_pct is None when
    compared=0 (nothing comparable on either side), which every aggregator
    below treats as "exclude this pair" rather than "count as a miss."
    This is the shared foundation every scoring method aggregates over —
    computed once per district pair, not once per method."""
    matrix = []
    for sv in source_vectors:
        row = []
        for tv in target_vectors:
            matched, compared, _ = count_matches(sv["row"], tv["row"], config)
            pct = round(100 * matched / compared, 2) if compared else None
            row.append({"score_pct": pct, "is_match": compared > 0 and pct >= threshold})
        matrix.append(row)
    return matrix


def score_from_matrix_count(matrix: list[list[dict]]) -> dict:
    """Method 'count' (v1, shipped default) — every pair is equally-weighted
    evidence. score = matched_pairs / total_pairs."""
    matched_pairs = sum(1 for row in matrix for c in row if c["score_pct"] is not None and c["is_match"])
    total_pairs   = sum(1 for row in matrix for c in row if c["score_pct"] is not None)
    score_pct = round(100 * matched_pairs / total_pairs, 2) if total_pairs else 0.0
    return {"matched_pairs": matched_pairs, "total_pairs": total_pairs, "score_pct": score_pct}


def score_from_matrix_coverage(matrix: list[list[dict]]) -> dict:
    """Method 'coverage' — existential: a target vector (column) counts as
    covered if AT LEAST ONE source vector (row) matches it. A target vector
    with zero matches has no historical precedent in the source's proven
    climate. score = fraction of target vectors covered; fully_covered is a
    strict flag (every target vector covered) reported alongside it, not
    averaged away."""
    n_targets = len(matrix[0]) if matrix else 0
    covered = sum(
        1 for j in range(n_targets)
        if any(matrix[i][j]["is_match"] for i in range(len(matrix)))
    )
    coverage_pct = round(100 * covered / n_targets, 2) if n_targets else 0.0
    return {
        "covered_target_vectors": covered,
        "total_target_vectors": n_targets,
        "coverage_pct": coverage_pct,
        "fully_covered": covered == n_targets and n_targets > 0,
    }


def score_from_matrix_symmetric(matrix: list[list[dict]]) -> dict:
    """Method 'symmetric' — coverage checked in BOTH directions. Forward =
    same as 'coverage' (every target vector has >=1 matching source).
    Backward = every SOURCE vector has >=1 matching target vector — catches
    a target that's climatically narrow and only ever lines up with a
    sliver of the source's historical range, since that target would pass
    forward coverage but fail backward coverage (most of the source's own
    variety of conditions never gets represented in the target).
    combined_pct = min(forward, backward) — conservative: both directions
    must hold up, not just one."""
    n_sources = len(matrix)
    n_targets = len(matrix[0]) if matrix else 0
    fwd_covered = sum(1 for j in range(n_targets) if any(matrix[i][j]["is_match"] for i in range(n_sources)))
    bwd_covered = sum(1 for i in range(n_sources) if any(matrix[i][j]["is_match"] for j in range(n_targets)))
    fwd_pct = round(100 * fwd_covered / n_targets, 2) if n_targets else 0.0
    bwd_pct = round(100 * bwd_covered / n_sources, 2) if n_sources else 0.0
    return {
        "forward_covered": fwd_covered, "forward_total": n_targets, "forward_coverage_pct": fwd_pct,
        "backward_covered": bwd_covered, "backward_total": n_sources, "backward_coverage_pct": bwd_pct,
        "combined_pct": round(min(fwd_pct, bwd_pct), 2),
        "fully_covered": fwd_pct == 100.0 and bwd_pct == 100.0,
    }


SCORE_FUNCS = {
    "count":     score_from_matrix_count,
    "coverage":  score_from_matrix_coverage,
    "symmetric": score_from_matrix_symmetric,
}

RANK_KEY = {
    "count":     lambda r: (r["score_pct"], r["total_pairs"]),
    "coverage":  lambda r: (r["coverage_pct"], r["covered_target_vectors"]),
    "symmetric": lambda r: (r["combined_pct"], r["forward_coverage_pct"], r["backward_coverage_pct"]),
}


def rank_targets(
    source_district: str,
    reference_year: int,
    config: CropConfig,
    target_districts: list[str],
    threshold: float = DEFAULT_THRESHOLD,
    source_window: int = 5,
    target_years: list[int] | None = None,
    top_n: int = 10,
    method: str = "count",
) -> list[dict]:
    """Score source_district against every district in target_districts,
    return top_n sorted per RANK_KEY[method]. method selects which of
    SCORE_FUNCS aggregates the shared pairwise matrix into a district score —
    'count' (v1 default), 'coverage' (existential per-target-vector), or
    'symmetric' (coverage checked both directions)."""
    if method not in SCORE_FUNCS:
        raise ValueError(f"Unknown scoring method: {method!r} — choose from {list(SCORE_FUNCS)}")

    available_years = set(discover_years(config))
    source_years = list(range(reference_year - source_window, reference_year))
    source_vectors = collect_vectors(source_district, source_years, config, available_years)
    if not source_vectors:
        raise ValueError(
            f"No stage-features data for source district {source_district!r} "
            f"in years {source_years}. District names must match the era5 "
            f"dataset exactly (FAO GAUL ADM2_NAME) — this is usually a town/city "
            f"name where the actual district is named differently, or a district "
            f"with no ERA5 data downloaded for that year range."
        )

    score_fn = SCORE_FUNCS[method]
    results = []
    for target_district in target_districts:
        if target_district == source_district:
            continue
        target_vectors = collect_vectors(target_district, target_years, config, available_years)
        if not target_vectors:
            continue
        matrix = compute_pair_matrix(source_vectors, target_vectors, config, threshold)
        scored = score_fn(matrix)
        results.append({
            "target_district": target_district,
            "source_vectors": len(source_vectors),
            "target_vectors": len(target_vectors),
            **scored,
        })

    results.sort(key=RANK_KEY[method], reverse=True)
    return results[:top_n]


# ── CLI ────────────────────────────────────────────────────────────────────────

def write_csv(results: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Fieldnames are derived from the results themselves rather than a fixed
    # list — 'count', 'coverage', and 'symmetric' each produce different
    # columns (see SCORE_FUNCS), and this way write_csv never needs updating
    # when a new method is added.
    fieldnames = list(results[0].keys()) if results else \
        ["target_district", "source_vectors", "target_vectors"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)
    print(f"\nSaved {len(results)} rows -> {out_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Score candidate districts for suitability, based on a source district's "
                     "known-good climate history vs each candidate's recent climate."
    )
    parser.add_argument("--source-district", type=str, required=True)
    parser.add_argument("--reference-year", type=int, required=True,
                        help="Anchor year for the source district's known-good climate window "
                             "(e.g. the year the variety was filed/known suitable).")
    parser.add_argument("--config", type=str, required=True,
                        help="Crop config JSON. E.g. tools/era5/crops/rice_short_kharif.json")
    parser.add_argument("--source-window", type=int, default=5,
                        help="Number of years immediately before --reference-year to use as "
                             "the source district's climate history.")
    parser.add_argument("--target-years", type=str, default=None,
                        help="Comma-separated target years. Default: the 5 most recent years "
                             "with available data for this crop/duration.")
    parser.add_argument("--target-window", type=int, default=5,
                        help="How many of the most recent available years to use as target "
                             "years, when --target-years isn't given.")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                        help="Match percentage (matched/compared x 100) a source-target vector "
                             "pair must reach to count as a match.")
    parser.add_argument("--target-district", type=str, default=None,
                        help="Score just this one candidate district instead of ranking all.")
    parser.add_argument("--target-districts", type=str, default=None,
                        help="Comma-separated candidate districts to rank (default: every "
                             "district found in the target years' data).")
    parser.add_argument("--top-n", type=int, default=10)
    parser.add_argument("--method", type=str, default="count", choices=list(SCORE_FUNCS),
                        help="Scoring method: 'count' (v1, matched_pairs/total_pairs), "
                             "'coverage' (existential — every target vector needs >=1 matching "
                             "source), 'symmetric' (coverage checked both directions).")
    parser.add_argument("--out", type=str, default=None, help="Optional CSV output path")
    args = parser.parse_args()

    config = load_config(args.config)
    if not config.similarity_thresholds:
        print(f"ERROR: {args.config} has no similarity_thresholds configured.")
        sys.exit(1)

    available_years = discover_years(config)
    if args.target_years:
        target_years = [int(y) for y in args.target_years.split(",")]
    else:
        target_years = available_years[-args.target_window:]

    if args.target_district:
        target_districts = [args.target_district]
    elif args.target_districts:
        target_districts = args.target_districts.split(",")
    else:
        target_districts = sorted(all_districts(target_years, config))

    print(f"\nConfig          : {args.config}")
    print(f"Crop            : {config.crop}  |  Duration: {config.duration_class} ({config.total_days}d)")
    print(f"Source          : {args.source_district}  (reference year {args.reference_year}, "
          f"window {args.source_window}y)")
    print(f"Target years    : {target_years}")
    print(f"Candidate targets: {len(target_districts)}")
    print(f"Match threshold : {args.threshold}%")
    print(f"Method          : {args.method}")

    try:
        results = rank_targets(
            args.source_district, args.reference_year, config, target_districts,
            threshold=args.threshold, source_window=args.source_window,
            target_years=target_years, top_n=args.top_n, method=args.method,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)

    if args.out:
        out_path = Path(args.out)
    else:
        source_slug = args.source_district.replace(" ", "_")
        out_path = SIMILARITY_DIR / f"{source_slug}_ref{args.reference_year}_{args.method}_suitability.csv"

    write_csv(results, out_path)


if __name__ == "__main__":
    main()
