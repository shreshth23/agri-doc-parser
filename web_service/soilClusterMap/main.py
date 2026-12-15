"""
National soil clusters — per-pixel map.
Run: uvicorn main:app --port 8006      (needs Earth Engine credentials, same as the soil tools)

Every 250 m SoilGrids pixel in India is assigned to its nearest national
centroid (same image algebra as tools/soilgrids/national_cluster.py) and
drawn as a Leaflet tile layer straight from Earth Engine. Nothing is
precomputed per pixel: the exported CSVs carry no coordinates, so the map is
rendered server-side by GEE.

Districts are the SOI layer (tools/era5/config.py DISTRICTS_FC): the centroids,
their median/IQR stats and the per-district labels all come from one
fit_global_full.py run on the all-attributes export (soilgrids_all_soi_NN.csv),
and the outlines from tools/export_soi_boundaries.py — every one keyed by the
LGD district code.

Colours and legend values come from tools/soilgrids/soil_similarity.py
cluster_legend() (one hue per cluster, ordered by soil similarity), which the
district scoring page uses too, so a cluster has the same colour in both.
"""

import json
import os
import sys
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse

HERE = Path(__file__).parent
REPO_ROOT = HERE.parent.parent
sys.path.append(str(REPO_ROOT))

CROP_ID = "rice_short_kharif"
CROP_CONFIG = REPO_ROOT / "tools" / "era5" / "crops" / f"{CROP_ID}.json"
GLOBAL_DIR = REPO_ROOT / "soil" / "global_clusters"
CLUSTER_SET = f"{CROP_ID}_soi"   # file prefix in soil/global_clusters/
CENTROIDS_PATH = GLOBAL_DIR / f"{CLUSTER_SET}_centroids.json"
LABELS_PATH = GLOBAL_DIR / f"{CROP_ID}_soi_district_labels_full.json"
NORM_STATS_PATH = GLOBAL_DIR / f"{CROP_ID}_soi_norm_stats.json"   # the stats the centroids were fitted on
GEOJSON_PATH = REPO_ROOT / "geodata" / "SOI_district_india.geojson"
TILE_TTL_S = 6 * 3600   # EE map tokens expire; refresh well before that


app = FastAPI(title="National Soil Clusters Map", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=1024)

_state: dict = {}


def _load_clusters() -> dict:
    if "clusters" in _state:
        return _state
    missing = [p.name for p in (CENTROIDS_PATH, NORM_STATS_PATH) if not p.exists()]
    if missing:
        raise HTTPException(status_code=503, detail=f"Missing in {GLOBAL_DIR}: {', '.join(missing)}")
    from tools.soilgrids.soil_similarity import cluster_legend

    with open(CENTROIDS_PATH, encoding="utf-8") as f:
        cen = json.load(f)
    with open(NORM_STATS_PATH, encoding="utf-8") as f:
        stats = json.load(f)
    cols, C = cen["feature_cols"], cen["centroids"]
    clusters, K = cluster_legend(CLUSTER_SET), len(C)
    _state.update(clusters=clusters, cols=cols, centroids=C, K=K, stats=stats)
    return _state


def _ee_image(only: int | None):
    """Returns the EE map id dict for the cluster image (optionally one cluster)."""
    from tools.soilgrids.cluster_soil import _init_ee, _build_feature_image, _normalize_image
    from tools.soilgrids.soil_vector_config import load_soil_vector_config
    from tools.soilgrids.national_cluster import _build_distance_argmin_image
    from tools.era5.config import DISTRICTS_FC

    st = _load_clusters()
    ee = _state.get("ee") or _init_ee()
    _state["ee"] = ee
    if "cluster_img" not in _state:
        config = load_soil_vector_config(CROP_CONFIG)
        image, cols = _build_feature_image(ee, config)
        if cols != st["cols"]:
            raise RuntimeError("Crop config features differ from the centroids file.")
        norm = _normalize_image(ee, image, cols, st["stats"])
        india = ee.FeatureCollection(DISTRICTS_FC).filter(ee.Filter.neq("DISTRICT_L", ""))   # as districts_fc()
        # A painted mask, not clipToCollection: clipping feature by feature leaves
        # half-transparent pixels along every district border.
        inside = ee.Image().byte().paint(india, 1)
        _state["cluster_img"] = _build_distance_argmin_image(ee, norm, cols, st["centroids"]).updateMask(inside)
    img = _state["cluster_img"]
    palette = [c["color"] for c in st["clusters"]]
    if only is not None:
        img = img.updateMask(img.eq(only))
    vis = img.visualize(min=0, max=st["K"] - 1, palette=palette)
    return vis.getMapId()


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(HERE / "index.html")


@app.get("/api/clusters")
def api_clusters():
    st = _load_clusters()
    return {"crop": CROP_ID, "k": st["K"], "clusters": st["clusters"]}


@app.get("/api/tiles")
def api_tiles(only: int | None = None):
    """Leaflet tile URL template for the cluster image; `only=k` isolates one cluster."""
    st = _load_clusters()
    if only is not None and not (0 <= only < st["K"]):
        raise HTTPException(status_code=400, detail=f"only must be in 0..{st['K'] - 1}")
    cache = _state.setdefault("tiles", {})
    hit = cache.get(only)
    if hit and time.time() - hit["t"] < TILE_TTL_S:
        return {"url": hit["url"]}
    try:
        mid = _ee_image(only)
    except Exception as exc:  # EE auth / project problems should be readable in the page
        raise HTTPException(status_code=503, detail=f"Earth Engine error: {exc}")
    url = mid["tile_fetcher"].url_format
    cache[only] = {"url": url, "t": time.time()}
    return {"url": url}


@app.get("/api/labels")
def api_labels():
    """Per-district cluster histograms (adm2_code -> {counts, dominant})."""
    if not LABELS_PATH.exists():
        raise HTTPException(status_code=404, detail="district labels file missing")
    with open(LABELS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return {d["adm2_code"]: {"counts": d["cluster_pixel_counts"], "dominant": d["dominant_cluster"],
                             "total": d["total_pixel_count"]} for d in data["districts"]}


@app.get("/api/geo")
def api_geo():
    with open(GEOJSON_PATH, encoding="utf-8") as f:
        return JSONResponse(json.load(f))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8006)))
