"""
Soil similarity explorer — pick a district, rank every other district by how
alike its soil is.
Run: uvicorn main:app --port 8007      (no Earth Engine needed; reads local files)

A district's soil is its share vector over the K national soil clusters
(soil/global_clusters/<set>_district_labels_full.json, from
fit_global_full.py on the SOI districts). Similarity is computed by
tools/soilgrids/soil_similarity.py — the same module the district scoring
page uses for its Soil % column — with both measures returned per row:

  cosine   share-vector cosine (clusters treated as unrelated categories)
  soft     soft cosine: neighbouring clusters earn partial credit through a
           Gaussian kernel over centroid distances

Districts are keyed by adm2_code (LGD code); names and states come from the
SOI export roster and outlines from geodata/SOI_district_india.geojson.
"""

import json
import math
import os
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response

HERE = Path(__file__).parent
REPO_ROOT = HERE.parent.parent
sys.path.append(str(REPO_ROOT))

from tools.soilgrids import soil_similarity as soil  # noqa: E402

CLUSTER_SET = soil.SOIL_CLUSTER_SETS["rice"]
GEOJSON_PATH = REPO_ROOT / "geodata" / "SOI_district_india.geojson"

app = FastAPI(title="Soil Similarity Explorer", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=1024)

_state: dict = {}


def _ready():
    missing = soil.missing_files(CLUSTER_SET)
    if missing:
        raise HTTPException(status_code=503, detail=f"Missing in soil/global_clusters: {', '.join(missing)}")


def _roster() -> dict[int, dict]:
    """{adm2_code: {code, district, state, label, flag, pixels}} for every SOI district."""
    if "roster" not in _state:
        _ready()
        _, _, totals = soil.load_soil_vectors(CLUSTER_SET)
        with open(soil.ROSTER_PATH, encoding="utf-8") as f:
            rows = json.load(f)["districts"]
        roster = {}
        for d in rows:
            code = int(d["adm2_code"])
            roster[code] = {"code": code, "district": d["district"], "state": d["state"],
                            "label": f"{d['district']}, {d['state']}",
                            "flag": soil.soil_flag(CLUSTER_SET, code), "pixels": totals.get(code, 0)}
        _state["roster"] = roster
    return _state["roster"]


def _district(code: int) -> dict:
    d = _roster().get(code)
    if d is None:
        raise HTTPException(status_code=404, detail=f"No SOI district with code {code}")
    return d


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(HERE / "index.html")


@app.get("/api/districts")
def api_districts():
    roster = _roster()
    return {"cluster_set": CLUSTER_SET, "k": soil.load_soil_vectors(CLUSTER_SET)[0], "low_pixels": soil.LOW_PIXELS,
            "sigma": round(soil.kernel(CLUSTER_SET)[0], 3),
            "districts": sorted(roster.values(), key=lambda d: d["label"])}


@app.get("/api/clusters")
def api_clusters():
    _ready()
    return {"clusters": soil.cluster_legend(CLUSTER_SET)}


@app.get("/api/similar")
def api_similar(code: int):
    """Every district's cosine and soft-cosine soil similarity to `code`, plus
    the source's cluster make-up. Rows are unsorted; the page sorts."""
    source = _district(code)
    if source["flag"] == "no_soil":
        raise HTTPException(status_code=422, detail=f"{source['label']} has no SoilGrids pixels, so no soil vector.")
    cosine = soil.soil_scores(CLUSTER_SET, code, "cosine")
    soft = soil.soil_scores(CLUSTER_SET, code, "soft")
    rows = [{**d, "cosine_pct": cosine.get(c), "soft_pct": soft.get(c)}
            for c, d in _roster().items() if c != code]
    return {"source": {**source, "clusters": soil.top_clusters(CLUSTER_SET, code, n=soil.load_soil_vectors(CLUSTER_SET)[0])},
            "results": rows}


@app.get("/api/district")
def api_district(code: int):
    """One district's full cluster make-up (largest share first)."""
    d = _district(code)
    return {**d, "clusters": soil.top_clusters(CLUSTER_SET, code, n=soil.load_soil_vectors(CLUSTER_SET)[0])}


@app.get("/api/kernel")
def api_kernel():
    """The soft-cosine cluster similarity matrix S (K x K): S_ij =
    exp(-d_ij^2 / 2 sigma^2), d_ij = distance between centroids i and j in the
    normalised 20-feature space the clusters were fitted in."""
    _ready()
    sigma, S = soil.kernel(CLUSTER_SET)
    _, cents = soil._centroids(CLUSTER_SET)
    d = [[round(math.dist(a, b), 3) for b in cents] for a in cents]
    return {"sigma": round(sigma, 3), "k": len(S), "S": [[round(x, 3) for x in row] for row in S], "d": d}


@app.get("/api/pair")
def api_pair(source: int, target: int):
    """Soft cosine for one pair, spelled out: the source x target block of S
    (clusters each district actually has), each cell's contribution
    p_i * S_ij * q_j to p'Sq, and the three quadratic forms."""
    _ready()
    k, vectors, _ = soil.load_soil_vectors(CLUSTER_SET)
    if source not in vectors or target not in vectors:
        raise HTTPException(status_code=422, detail="Both districts need a soil vector.")
    sigma, S = soil.kernel(CLUSTER_SET)
    p, q = vectors[source], vectors[target]
    rows = sorted((i for i in range(k) if p[i] > 0), key=lambda i: -p[i])
    cols = sorted((j for j in range(k) if q[j] > 0), key=lambda j: -q[j])
    psq, psp, qsq = soil._quad(p, S, q), soil._quad(p, S, p), soil._quad(q, S, q)
    return {
        "sigma": round(sigma, 3),
        "rows": [{"id": i, "share": p[i]} for i in rows],
        "cols": [{"id": j, "share": q[j]} for j in cols],
        "S": [[round(S[i][j], 3) for j in cols] for i in rows],
        "contrib": [[p[i] * S[i][j] * q[j] for j in cols] for i in rows],
        "pSq": psq, "pSp": psp, "qSq": qsq,
        "soft": psq / math.sqrt(psp * qsq) if psp and qsq else 0.0,
        "cosine": soil.similarity(p, q, "cosine"),
    }


@app.get("/api/geo")
def api_geo():
    if "geo" not in _state:
        _state["geo"] = GEOJSON_PATH.read_bytes()
    return Response(_state["geo"], media_type="application/geo+json")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8007)))
