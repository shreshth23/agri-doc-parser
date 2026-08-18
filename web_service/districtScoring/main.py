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

CROPS_DIR = REPO_ROOT / "tools" / "era5" / "crops"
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


@app.get("/api/run")
def run_scoring(
    crop: Annotated[str, Query()],
    source_district: Annotated[str, Query()],
    reference_year: Annotated[int, Query()],
    source_window: Annotated[int, Query(ge=1, le=20)] = 5,
    target_window: Annotated[int, Query(ge=1, le=20)] = 5,
    threshold: Annotated[float, Query(ge=0, le=100)] = 70.0,
    top_n: Annotated[int, Query(ge=1, le=1000)] = 1000,
    method: Annotated[ScoringMethod, Query()] = "count",
) -> dict:
    config = get_config(crop)
    available_years = discover_years(config)
    target_years = available_years[-target_window:]

    start = time.perf_counter()
    results = rank_targets(
        source_district, reference_year, config,
        target_districts=sorted(all_districts(target_years, config)),
        threshold=threshold, source_window=source_window,
        target_years=target_years, top_n=top_n, method=method,
    )
    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)

    source_years = list(range(reference_year - source_window, reference_year))
    return {
        "params": {
            "crop": crop, "source_district": source_district, "reference_year": reference_year,
            "source_window": source_window, "target_window": target_window, "threshold": threshold,
            "method": method,
        },
        "resolved": {
            "source_years": [y for y in source_years if y in available_years],
            "target_years": target_years,
            "source_vectors": results[0]["source_vectors"] if results else 0,
        },
        "elapsed_ms": elapsed_ms,
        "count": len(results),
        "results": results,
    }


@app.get("/api/detail")
def run_detail(
    crop: Annotated[str, Query()],
    source_district: Annotated[str, Query()],
    target_district: Annotated[str, Query()],
    reference_year: Annotated[int, Query()],
    source_window: Annotated[int, Query(ge=1, le=20)] = 5,
    target_window: Annotated[int, Query(ge=1, le=20)] = 5,
    threshold: Annotated[float, Query(ge=0, le=100)] = 70.0,
    method: Annotated[ScoringMethod, Query()] = "count",
) -> dict:
    """Full pairwise breakdown for one source/target district pair — powers
    the click-through detail panel's heatmap and feature match-rate list.
    The heatmap itself is identical regardless of method (same underlying
    pairwise matrix); only the aggregate stat tiles (score_pct vs
    coverage_pct vs combined_pct) change with the selected method."""
    config = get_config(crop)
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


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="localhost", port=PORT, reload=True)
