"""
Soil Cluster Vectors — visualization service.
Run: uvicorn main:app --reload --port 8005

Leaflet choropleth over soil/vectors/{crop}/district_soil_profiles.json —
colors every district by its DOMINANT cluster's value for a selected soil
property (clay%, pH, ...), and shows the full per-cluster breakdown (area
fraction, pixel count, raw+normalized centroids) for whichever district you
click. No MongoDB — pure local-file visualization, same Mongo-free
convention as districtScoring.

District boundary polygons come from geodata/GAUL_district_india.geojson —
FAO/GAUL/2015/level2's OWN geometries (see tools/export_gaul_boundaries.py),
not the separate GADM-derived file districtScoring's /api/geo uses. Soil
profiles are already keyed by GAUL's ADM2_CODE (the exact same identity used
to build them via cluster_soil.py), so this is a plain exact-code lookup —
no fuzzy name matching, no old-vs-new-boundary-vintage drift (a district's
computed cluster centroid can never fall outside its own drawn shape, since
both come from the identical GAUL polygon), and no same-name-different-state
collisions (e.g. Raigarh in both Chhattisgarh and Maharashtra get their own
distinct codes and shapes). A district only has no boundary here if it has
no soil profile at all (Mumbai City — no natural soil pixels) or was never
in GAUL's India district set to begin with (Jammu & Kashmir/Ladakh — GAUL
provides no district-level subdivisions for that region under any country
label, a known upstream data gap, not something this lookup can fix).
"""

import json
import os
import sys
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

HERE = Path(__file__).parent
REPO_ROOT = HERE.parent.parent
sys.path.append(str(REPO_ROOT))

from tools.pan_lookup import load_gaul_district_lookup, load_district_lookup, match_district  # noqa: E402

VECTORS_DIR = REPO_ROOT / "soil" / "vectors"
PORT = int(os.environ.get("PORT", 8005))

app = FastAPI(title="Soil Cluster Vectors Viewer", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])

# District boundary lookups — loaded once, reused across requests, same
# convention as districtScoring's _district_geo_cache. Two sources kept side
# by side deliberately (not a migration in progress): /api/geo (GAUL-native,
# exact adm2_code join) is the fixed version; /api/geo-old (the original
# GADM-derived file, fuzzy name join) is kept reachable at GET /old purely so
# the before/after can be compared visually — see the centroid-outside-
# boundary bug this module's docstring explains.
_geo_lookup_cache: dict[int, dict] | None = None
_geo_lookup_cache_old: dict[str, list[dict]] | None = None
# Per-crop profiles cache — {crop_id: [profile, ...]} — static local files,
# load once per crop rather than re-reading JSON on every request.
_profiles_cache: dict[str, list[dict]] = {}


def get_geo_lookup() -> dict[int, dict]:
    global _geo_lookup_cache
    if _geo_lookup_cache is None:
        _geo_lookup_cache = load_gaul_district_lookup()
    return _geo_lookup_cache


def get_geo_lookup_old() -> dict[str, list[dict]]:
    global _geo_lookup_cache_old
    if _geo_lookup_cache_old is None:
        _geo_lookup_cache_old = load_district_lookup()
    return _geo_lookup_cache_old


def get_profiles(crop_id: str) -> list[dict]:
    if crop_id not in _profiles_cache:
        path = VECTORS_DIR / crop_id / "district_soil_profiles.json"
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"No soil vectors found for crop {crop_id!r}.")
        with open(path, encoding="utf-8") as f:
            _profiles_cache[crop_id] = json.load(f)
    return _profiles_cache[crop_id]


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(HERE / "index.html")


@app.get("/old", include_in_schema=False)
def serve_index_old():
    # Same page — index.html detects the /old path client-side and points
    # its fetches at /api/geo-old instead of /api/geo.
    return FileResponse(HERE / "index.html")


@app.get("/api/crops")
def get_crops() -> list[dict]:
    """Every crop under soil/vectors/ that has a district_soil_profiles.json."""
    if not VECTORS_DIR.exists():
        return []
    crops = []
    for d in sorted(VECTORS_DIR.iterdir()):
        profile_file = d / "district_soil_profiles.json"
        if not profile_file.exists():
            continue
        with open(profile_file, encoding="utf-8") as f:
            profiles = json.load(f)
        feature_cols = sorted(profiles[0]["clusters"][0]["centroid_raw"].keys()) if profiles else []
        crops.append({"id": d.name, "district_count": len(profiles), "feature_cols": feature_cols})
    return crops


def _feature_props(p: dict) -> dict:
    top = max(p["clusters"], key=lambda c: c["area_fraction"])
    props = {
        "district": p["district"],
        "state": p["state"],
        "n_clusters": len(p["clusters"]),
        "coverage_actual": p["coverage_actual"],
        "top_area_fraction": top["area_fraction"],
    }
    props.update(top["centroid_raw"])
    return props


@app.get("/api/geo")
def get_geo(crop: Annotated[str, Query()]) -> dict:
    """District boundaries + each district's DOMINANT (largest area_fraction)
    cluster's raw centroid values flattened into properties — drives the
    choropleth. Full per-cluster breakdown is fetched separately per click
    via /api/district, keeping this payload lean.

    GAUL-native boundaries, exact adm2_code join — see module docstring."""
    profiles = get_profiles(crop)
    lookup = get_geo_lookup()

    features = []
    unmatched = []
    for p in profiles:
        entry = lookup.get(p.get("adm2_code"))
        if entry is None:
            unmatched.append(p["district"])
            continue
        features.append({"type": "Feature", "properties": _feature_props(p), "geometry": entry["geometry"]})

    return {"type": "FeatureCollection", "features": features, "unmatched": unmatched}


@app.get("/api/geo-old")
def get_geo_old(crop: Annotated[str, Query()]) -> dict:
    """Same as /api/geo, but against the ORIGINAL GADM-derived boundary file
    (geodata/District_pan_india.geojson) via fuzzy name matching — kept
    reachable at GET /old purely for a visual before/after comparison
    against the GAUL-native /api/geo fix. Not used by districtScoring,
    which still calls tools.pan_lookup.match_district directly itself."""
    profiles = get_profiles(crop)
    lookup = get_geo_lookup_old()

    features = []
    unmatched = []
    for p in profiles:
        entry = match_district(p["district"], None, lookup)
        if entry is None:
            unmatched.append(p["district"])
            continue
        features.append({"type": "Feature", "properties": _feature_props(p), "geometry": entry["geometry"]})

    return {"type": "FeatureCollection", "features": features, "unmatched": unmatched}


@app.get("/api/district")
def get_district(
    crop: Annotated[str, Query()],
    district: Annotated[str, Query()],
    state: Annotated[str, Query()],
) -> dict:
    """Full profile (every dominant cluster, raw+normalized centroids) for
    one district — powers the click-through detail panel."""
    profiles = get_profiles(crop)
    p = next((x for x in profiles if x["district"] == district and x["state"] == state), None)
    if p is None:
        raise HTTPException(
            status_code=404,
            detail=f"No soil profile for district={district!r}, state={state!r} under crop {crop!r}.",
        )
    return p


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="localhost", port=PORT, reload=True)
