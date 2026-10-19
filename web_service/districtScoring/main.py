"""
District Suitability Scoring Dashboard — FastAPI backend
Run:  uvicorn main:app --reload --port 8002

Lets you tune the climate-similarity scoring parameters (match threshold,
source/target year windows) and immediately see the full ranked table of
candidate target districts, instead of re-running the CLI and re-reading a
CSV for every parameter change.

No MongoDB — this is pure climate-vector scoring over the local
era5/stage_features/*.csv files, via tools/era5/district_suitability.py in
the sibling agri-doc-parser project tree (same repo, imported as a normal
package — see sys.path setup below).
"""

import difflib
import os
import sys
import time
from pathlib import Path
from typing import Annotated, Literal

ScoringMethod = Literal["count", "coverage", "symmetric"]

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

HERE = Path(__file__).parent
REPO_ROOT = HERE.parent.parent  # agri-doc-parser/
# append, not insert(0): agri-doc-parser/ has its OWN main.py (the extraction
# pipeline) — putting REPO_ROOT ahead of this directory would let "import
# main" resolve to the wrong file when uvicorn's --reload subprocess
# re-imports "main" fresh.
sys.path.append(str(REPO_ROOT))

from tools.era5.crop_config import load_config  # noqa: E402
from tools.era5.climate_similarity import discover_years  # noqa: E402
from tools.era5.district_suitability import all_districts, collect_vectors, pairwise_detail, rank_targets  # noqa: E402
from tools.pan_lookup import load_district_lookup, match_district  # noqa: E402
from tools.district_aliases import resolve_alias  # noqa: E402
from tools.rules.catalog import available_crops, get_catalog  # noqa: E402
from tools.rules.engine import RuleError, apply_rules, rule_metadata, summarize_row  # noqa: E402
from tools.rules.frame import build_frame  # noqa: E402

CROPS_DIR = REPO_ROOT / "tools" / "era5" / "crops"

# Which result field carries each scoring method's headline percentage —
# what a "penalize" rule effect scales into adjusted_score_pct. Mirrors
# RANK_KEY's primary key in district_suitability.py.
SCORE_FIELD = {"count": "score_pct", "coverage": "coverage_pct", "symmetric": "combined_pct"}
PORT = int(os.environ.get("PORT", 8002))

app = FastAPI(title="District Suitability Scoring", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])

# Loaded crop configs cache — {crop_id: CropConfig} — configs don't change
# while the server runs, and load_config()/discover_years() both re-read the
# filesystem, so this avoids repeating that on every /api/sources or /api/run.
_config_cache: dict[str, object] = {}


def get_config(crop_id: str):
    if crop_id in _config_cache:
        return _config_cache[crop_id]
    path = CROPS_DIR / f"{crop_id}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Unknown crop id: {crop_id!r}")
    config = load_config(path)
    if not config.similarity_thresholds:
        raise HTTPException(status_code=400, detail=f"{crop_id} has no similarity_thresholds configured.")
    _config_cache[crop_id] = config
    return config


# Every district name that appears anywhere in a crop's era5 data, across all
# downloaded years — {crop_id: {district_name, ...}}. This is the "is this
# name even valid" check: era5/district_suitability.py matches district
# names exactly (FAO GAUL ADM2_NAME, no fuzzy matching), so a typo or a
# town/city name where the district is called something else (e.g. "Umiam"
# vs its district "Ri Bhoi") used to only surface as a confusing "no data
# found" error deep inside rank_targets(). Validating up front — same
# districts/config-wide cache, no extra CSV scanning per request — lets us
# fail fast with a clear message and a suggestion.
_known_districts_cache: dict[str, set[str]] = {}


def get_known_districts(crop_id: str, config) -> set[str]:
    if crop_id not in _known_districts_cache:
        _known_districts_cache[crop_id] = all_districts(discover_years(config), config)
    return _known_districts_cache[crop_id]


def resolve_district(name: str, valid: set[str], role: str) -> str:
    """Resolves `name` to a district this crop actually has era5 data for.
    Tries, in order:
      1. Exact match.
      2. Known alias (tools/district_aliases.py) — official renames like
         Shivamogga/Shimoga or Kalaburagi/Gulbarga, where old and new
         spellings differ too much for fuzzy matching to bridge reliably
         (Kalaburagi vs Gulbarga scores ~0.22). Resolved silently — these
         are known-equivalent, not a guess.
      3. State-qualified match — a handful of names exist in more than one
         state (Bilaspur: Chhattisgarh AND Himachal Pradesh; see
         build_stage_vectors.py's ambiguous_names handling, which is why
         those show up here as "Bilaspur (Chhattisgarh)" etc, not bare).
         A bare "Bilaspur" query is genuinely ambiguous — NOT auto-resolved
         to either one (that would silently guess wrong ~half the time,
         worse than the crash this whole function exists to prevent) —
         unless only one of them actually has data for this crop/year, in
         which case there's nothing to disambiguate. Otherwise raises 404
         listing exactly the state-qualified options, not generic fuzzy
         noise (which for a short name like "Bilaspur" against much longer
         "Bilaspur (...)" strings scores too low to surface them at all).
      4. difflib fuzzy match (cheap, good enough for typo-level corrections)
         — but only as a *suggestion*, not applied automatically, since
         unlike an alias this is a guess.
    Raises 404 with a suggestion if none of the above find anything.
    Call before doing any real scoring work so a bad/renamed/ambiguous
    district name fails fast (or resolves fast) instead of surfacing as an
    opaque "no vectors found" error mid-computation."""
    if name in valid:
        return name

    alias = resolve_alias(name, valid)
    if alias:
        return alias

    qualified = sorted(v for v in valid if v.startswith(f"{name} ("))
    if len(qualified) == 1:
        return qualified[0]
    if len(qualified) > 1:
        raise HTTPException(
            status_code=404,
            detail=(
                f"{role.capitalize()} district {name!r} exists in more than one state — "
                f"which one did you mean: {', '.join(qualified)}?"
            ),
        )

    suggestions = difflib.get_close_matches(name, valid, n=3, cutoff=0.6)
    hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
    raise HTTPException(
        status_code=404,
        detail=f"Unknown {role} district {name!r} — no era5 data for this crop under that name.{hint}",
    )


# Pan-India district boundary lookup (same geodata/District_pan_india.geojson +
# fuzzy name-matcher used by the Variety Browser's suitability map) — loaded
# once and cached, since it's a 31MB file re-parsed on every use otherwise.
_district_geo_cache: dict[str, list[dict]] | None = None


def get_district_geo_lookup() -> dict[str, list[dict]]:
    global _district_geo_cache
    if _district_geo_cache is None:
        _district_geo_cache = load_district_lookup()
    return _district_geo_cache


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(HERE / "index.html")


@app.get("/api/crops")
def get_crops() -> list[dict]:
    """Every crop config that actually has similarity_thresholds set — the
    only ones this scoring tool can run against."""
    crops = []
    for path in sorted(CROPS_DIR.glob("*.json")):
        try:
            config = load_config(path)
        except Exception:
            continue
        if not config.similarity_thresholds:
            continue
        crops.append({
            "id": path.stem,
            "crop": config.crop,
            "duration_class": config.duration_class,
            "season": config.season,
            "total_days": config.total_days,
            "feature_count": len(config.similarity_thresholds),
        })
    return crops


@app.get("/api/sources")
def get_sources(crop: Annotated[str, Query()]) -> dict:
    """Years and districts that actually have data for this crop — the
    dashboard restricts source-district/reference-year selection to these
    rather than letting the user pick a year/district with no data."""
    config = get_config(crop)
    years = discover_years(config)
    if not years:
        raise HTTPException(status_code=404, detail=f"No stage-features data found for {crop!r}.")
    districts = sorted(all_districts(years, config))
    return {"years": years, "districts": districts}


# Rules and signals differ by crop: tools/rules/common/ applies to every crop,
# tools/rules/crops/<crop>/ to one. A crop's catalogue (the two merged) is
# loaded and cross-checked once (tools.rules.catalog.get_catalog caches it);
# restart the server after adding/editing a JSON file there.
def get_rule_catalog(crop_name: str | None = None):
    """Catalogue for a crop *name* ("rice" — CropConfig.crop, not a config id)."""
    try:
        return get_catalog(crop_name)
    except RuleError as exc:
        raise HTTPException(status_code=500, detail=f"Rule definitions are invalid: {exc}")


def _catalogs_for(crop: str | None) -> list:
    """The catalogue of one crop config id, or of every crop that has rules."""
    if crop:
        return [get_rule_catalog(get_config(crop).crop)]
    return [get_rule_catalog(name) for name in (available_crops() or [None])]


def _merge_described(catalogs: list, describe, key) -> list[dict]:
    """Concatenate per-crop listings; what lives in common/ appears once."""
    seen, out = set(), []
    for catalog in catalogs:
        for item in describe(catalog):
            if key(item) not in seen:
                seen.add(key(item))
                out.append(item)
    return out


@app.get("/api/rules")
def get_rule_list(crop: Annotated[str | None, Query(description="Crop config id, e.g. rice_short_kharif. Omit for the rules of every crop.")] = None) -> list[dict]:
    """The rules for one crop — a new filter is just a new JSON file under
    tools/rules/crops/<crop>/definitions/ (or common/definitions/). Each rule
    carries `scope`: "common" or its crop. Powers the rules panel in the UI."""
    return _merge_described(_catalogs_for(crop),
                            lambda c: [rule_metadata(r, c) for r in c.rules.values()],
                            lambda r: (r["scope"], r["id"]))


@app.get("/api/signals")
def get_signal_list(crop: Annotated[str | None, Query()] = None) -> list[dict]:
    """The signals for one crop (or every crop) — the named measurements rules
    are built from — with what each reads, its arguments and which rules use it."""
    return _merge_described(_catalogs_for(crop), lambda c: c.describe_signals(), lambda s: (s["scope"], s["id"]))


@app.get("/api/variables")
def get_variable_list(crop: Annotated[str | None, Query()] = None) -> list[dict]:
    """Every variable a signal can read, and the source that provides it. With
    `crop` (a config id), exactly what exists for that crop configuration."""
    if crop:
        config = get_config(crop)
        return get_rule_catalog(config.crop).describe_variables(config)
    return _merge_described(_catalogs_for(None), lambda c: c.describe_variables(),
                            lambda v: (v["scope"], v["source"], v["variable"]))


@app.get("/api/run")
def run_scoring(
    crop: Annotated[str, Query()],
    source_district: Annotated[str, Query()],
    reference_year: Annotated[int, Query()],
    source_window: Annotated[int, Query(ge=1, le=20)] = 5,
    target_window: Annotated[int, Query(ge=1, le=20)] = 5,
    threshold: Annotated[float, Query(ge=0, le=100)] = 50.0,
    top_n: Annotated[int, Query(ge=1, le=1000)] = 1000,
    method: Annotated[ScoringMethod, Query()] = "count",
    rules: Annotated[str | None, Query(description="Comma-separated rule ids from /api/rules; omit for plain scoring.")] = None,
    rule_action: Annotated[Literal["annotate", "hide"], Query()] = "annotate",
    trait: Annotated[list[str] | None, Query(description="Variety trait for rules, repeatable: trait=<dotted.path.in.variety.record>:<value>, e.g. trait=agronomic_attributes.tolerance_heat:sensitive. Which paths matter is defined by the rule files (see /api/rules).")] = None,
) -> dict:
    config = get_config(crop)
    requested_source_district = source_district
    source_district = resolve_district(source_district, get_known_districts(crop, config), "source")
    available_years = discover_years(config)
    target_years = available_years[-target_window:]

    start = time.perf_counter()
    try:
        results = rank_targets(
            source_district, reference_year, config,
            target_districts=sorted(all_districts(target_years, config)),
            threshold=threshold, source_window=source_window,
            target_years=target_years, top_n=top_n, method=method,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)

    rules_block = None
    if rules:
        results, rules_block = _apply_rules_to_results(
            results, config, target_years, set(available_years), method, rules, rule_action,
            traits=_parse_traits(trait), source_district=source_district,
            source_years=list(range(reference_year - source_window, reference_year)),
        )

    source_years = list(range(reference_year - source_window, reference_year))
    response = {
        "params": {
            "crop": crop, "source_district": source_district, "reference_year": reference_year,
            "source_window": source_window, "target_window": target_window, "threshold": threshold,
            "method": method,
        },
        "resolved": {
            "source_years": [y for y in source_years if y in available_years],
            "target_years": target_years,
            "source_vectors": results[0]["source_vectors"] if results else 0,
            "source_district_alias": (
                {"requested": requested_source_district, "used": source_district}
                if source_district != requested_source_district else None
            ),
        },
        "elapsed_ms": elapsed_ms,
        "count": len(results),
        "results": results,
    }
    if rules_block is not None:
        response["rules"] = rules_block
    return response


def _parse_traits(trait_params: list[str] | None) -> dict[str, str]:
    """['a.b:value', ...] -> {'a.b': 'value'}. Split on the FIRST colon only
    (values are free text), blank values dropped."""
    traits: dict[str, str] = {}
    for item in trait_params or []:
        path, sep, value = item.partition(":")
        if not sep or not path.strip():
            raise HTTPException(status_code=400, detail=f"Bad trait {item!r}: expected <path>:<value>.")
        if value.strip():
            traits[path.strip()] = value.strip()
    return traits


def _apply_rules_to_results(results, config, target_years, available_years, method, rules_param,
                             rule_action, traits, source_district, source_years):
    """Annotate each ranked row with rule_results/rules_summary (and
    adjusted_score_pct when a penalize rule fired); optionally drop excluded
    rows. Ranking order is left exactly as scored — rules never re-sort."""
    catalog = get_rule_catalog(config.crop)
    ids = [r.strip() for r in rules_param.split(",") if r.strip()]
    unknown = [r for r in ids if r not in catalog.rules]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown rule id(s) {unknown} for crop {config.crop!r}; see /api/rules.")
    selected = [catalog.rules[r] for r in ids]

    # Only rules that compare against the source district need its frame.
    source_frame = (build_frame(source_district, source_years, config, catalog=catalog,
                                available_years=available_years)
                    if catalog.needs_source_frame(selected) else None)

    counts: dict[str, dict[str, int]] = {r["id"]: {} for r in selected}
    score_field = SCORE_FIELD[method]
    for row in results:
        frame = build_frame(row["target_district"], target_years, config, catalog=catalog,
                            available_years=available_years)
        row_results = apply_rules(selected, crop=config.crop, traits=traits, vectors=frame,
                                  source_vectors=source_frame, catalog=catalog, config=config)
        row["rule_results"] = row_results
        row["rules_summary"] = summarize_row(row_results)
        if row["rules_summary"]["score_factor"] != 1.0 and row.get(score_field) is not None:
            row["adjusted_score_pct"] = round(row[score_field] * row["rules_summary"]["score_factor"], 1)
        for rr in row_results:
            counts[rr["rule_id"]][rr["status"]] = counts[rr["rule_id"]].get(rr["status"], 0) + 1

    hidden = 0
    if rule_action == "hide":
        kept = [r for r in results if not r["rules_summary"]["excluded"]]
        hidden = len(results) - len(kept)
        results = kept

    return results, {
        "applied": ids, "action": rule_action, "traits": traits,
        "status_counts": counts, "hidden": hidden,
        "rules": {r["id"]: {"name": r["name"], "effect": r["decision"]["effect"]["type"]} for r in selected},
    }


@app.get("/api/detail")
def run_detail(
    crop: Annotated[str, Query()],
    source_district: Annotated[str, Query()],
    target_district: Annotated[str, Query()],
    reference_year: Annotated[int, Query()],
    source_window: Annotated[int, Query(ge=1, le=20)] = 5,
    target_window: Annotated[int, Query(ge=1, le=20)] = 5,
    threshold: Annotated[float, Query(ge=0, le=100)] = 50.0,
    method: Annotated[ScoringMethod, Query()] = "count",
) -> dict:
    """Full pairwise breakdown for one source/target district pair — powers
    the click-through detail panel's heatmap and feature match-rate list.
    The heatmap itself is identical regardless of method (same underlying
    pairwise matrix); only the aggregate stat tiles (score_pct vs
    coverage_pct vs combined_pct) change with the selected method."""
    config = get_config(crop)
    known = get_known_districts(crop, config)
    source_district = resolve_district(source_district, known, "source")
    target_district = resolve_district(target_district, known, "target")
    available_years = set(discover_years(config))
    target_years = sorted(available_years)[-target_window:]
    source_years = list(range(reference_year - source_window, reference_year))

    source_vectors = collect_vectors(source_district, source_years, config, available_years)
    target_vectors = collect_vectors(target_district, target_years, config, available_years)
    if not source_vectors:
        raise HTTPException(status_code=404, detail=f"No source vectors for {source_district!r} in {source_years}.")
    if not target_vectors:
        raise HTTPException(status_code=404, detail=f"No target vectors for {target_district!r} in {target_years}.")

    detail = pairwise_detail(source_vectors, target_vectors, config, threshold, method=method)
    return {
        "source_district": source_district,
        "target_district": target_district,
        "source_vectors": [{"year": v["year"], "offset": v["offset"]} for v in source_vectors],
        "target_vectors": [{"year": v["year"], "offset": v["offset"]} for v in target_vectors],
        **detail,
    }


@app.get("/api/geo")
def get_geo(districts: Annotated[str, Query()]) -> dict:
    """Boundary polygons for the given district names, for the results map.

    era5/district_suitability district names come from FAO GAUL (ADM2_NAME);
    the boundary polygons come from the separate pan-India GADM-derived file
    used by the Variety Browser's suitability map (tools/pan_lookup.py). The
    two datasets don't share IDs, so districts are joined by the same
    normalized/fuzzy name match already used there — not every name resolves
    (renamed/split districts, a few name collisions), so unmatched names are
    reported back rather than silently dropped."""
    names = [d.strip() for d in districts.split(",") if d.strip()]
    lookup = get_district_geo_lookup()

    features = []
    unmatched = []
    for name in names:
        entry = match_district(name, None, lookup)
        if entry is None:
            unmatched.append(name)
            continue
        features.append({
            "type": "Feature",
            "properties": {
                "district": name,
                "matched_name": entry["district"],
                "match_type": entry["match_type"],
            },
            "geometry": entry["geometry"],
        })

    return {"type": "FeatureCollection", "features": features, "unmatched": unmatched}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="localhost", port=PORT, reload=True)
