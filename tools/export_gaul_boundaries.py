"""
Export FAO/GAUL/2015/level2's own India district geometries to a local
geojson — the single source of truth both computation (era5 climate,
soilgrids clustering — already keyed by GAUL's ADM2_CODE) and map display
should use, eliminating the drift between GAUL and the separate GADM-derived
geodata/District_pan_india.geojson (different vintage/extent for the same
district names — see soilViewer's centroid-outside-boundary bug).

One-time setup step. Fetched in batches — a full-geometry .getInfo() over
all ~573 districts in one request risks GEE's response-size cap (seen
before in this project at far fewer, more detailed polygons).

Usage:
    python -m tools.export_gaul_boundaries
    python -m tools.export_gaul_boundaries --chunk-size 50
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .era5.config import GEE_PROJECT, GAUL_DISTRICTS_FC as DISTRICTS_FC, GAUL_INDIA_FILTER as INDIA_FILTER

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = REPO_ROOT / "geodata" / "GAUL_district_india.geojson"

DEFAULT_CHUNK_SIZE = 30


def _init_ee():
    import ee
    try:
        ee.Initialize(project=GEE_PROJECT)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=GEE_PROJECT)
    return ee


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    args = parser.parse_args()

    ee = _init_ee()

    roster_fc = (
        ee.FeatureCollection(DISTRICTS_FC)
        .filter(ee.Filter.eq(*INDIA_FILTER))
        .select(["ADM1_NAME", "ADM2_NAME", "ADM2_CODE"], None, False)  # retainGeometry=False — cheap roster only
    )
    roster = [f["properties"] for f in roster_fc.getInfo()["features"]]
    print(f"India districts in {DISTRICTS_FC}: {len(roster)}")

    features = []
    for start in range(0, len(roster), args.chunk_size):
        chunk_codes = [d["ADM2_CODE"] for d in roster[start:start + args.chunk_size]]
        chunk_fc = (
            ee.FeatureCollection(DISTRICTS_FC)
            .filter(ee.Filter.inList("ADM2_CODE", chunk_codes))
            .select(["ADM1_NAME", "ADM2_NAME", "ADM2_CODE"])  # keeps geometry this time
        )
        info = chunk_fc.getInfo()
        features.extend(info["features"])
        print(f"  [{start + len(chunk_codes)}/{len(roster)}] fetched ({len(info['features'])} in this batch)")

    geojson = {"type": "FeatureCollection", "features": features}
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(geojson, f)

    print(f"\nWrote {len(features)} districts -> {OUT_PATH} ({OUT_PATH.stat().st_size / 1e6:.1f} MB)")
    if len(features) != len(roster):
        print(f"[WARN] expected {len(roster)} districts, got {len(features)} — some may have failed to fetch.")


if __name__ == "__main__":
    main()
