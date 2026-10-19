"""
Export the SOI district boundaries (the layer everything is being moved onto,
see tools/era5/config.py districts_fc) to a local geojson for map display —
the SOI counterpart of tools/export_gaul_boundaries.py.

Properties are the same three the viewers already read: ADM1_NAME, ADM2_NAME,
ADM2_CODE (LGD code as a number) — so a district's outline joins to its soil
labels / climate rows by ADM2_CODE exactly.

The SOI polygons carry ~8x the vertices of GAUL's (too heavy for a browser as
is), so each outline is simplified to --simplify-m metres and coordinates are
rounded to 5 decimals. This file is for DRAWING only: every computation
(pixel sampling, district means) runs on the full polygons in Earth Engine.

Usage:
    python -m tools.export_soi_boundaries
    python -m tools.export_soi_boundaries --simplify-m 100 --chunk-size 20
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .era5.config import GEE_PROJECT, DISTRICTS_FC, districts_fc

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = REPO_ROOT / "geodata" / "SOI_district_india.geojson"

DEFAULT_CHUNK_SIZE = 30
DEFAULT_SIMPLIFY_M = 50


def _init_ee():
    import ee
    try:
        ee.Initialize(project=GEE_PROJECT)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=GEE_PROJECT)
    return ee


def _round(coords, ndigits: int = 5):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], ndigits), round(coords[1], ndigits)]
    return [_round(c, ndigits) for c in coords]


def _clean(geometry: dict) -> dict:
    """Round coordinates; keep only the polygon parts of a GeometryCollection
    (simplifying can leave stray lines/points behind)."""
    if geometry["type"] == "GeometryCollection":
        polys = []
        for g in geometry["geometries"]:
            if g["type"] == "Polygon":
                polys.append(g["coordinates"])
            elif g["type"] == "MultiPolygon":
                polys.extend(g["coordinates"])
        geometry = {"type": "MultiPolygon", "coordinates": polys}
    return {"type": geometry["type"], "coordinates": _round(geometry["coordinates"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    parser.add_argument("--simplify-m", type=float, default=DEFAULT_SIMPLIFY_M,
                        help="Outline simplification tolerance in metres (0 = keep every vertex).")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--limit", type=int, help="Only the first N districts (size test).")
    args = parser.parse_args()

    ee = _init_ee()
    districts = districts_fc(ee)

    roster = [f["properties"] for f in
              districts.select(["ADM1_NAME", "ADM2_NAME", "ADM2_CODE"], None, False).getInfo()["features"]]
    roster.sort(key=lambda d: d["ADM2_CODE"])
    if args.limit:
        roster = roster[:args.limit]
    print(f"Districts in {DISTRICTS_FC} (with an LGD code): {len(roster)}")

    if args.simplify_m > 0:
        districts = districts.map(lambda f: f.setGeometry(f.geometry().simplify(args.simplify_m)))

    features = []
    for start in range(0, len(roster), args.chunk_size):
        codes = [d["ADM2_CODE"] for d in roster[start:start + args.chunk_size]]
        info = districts.filter(ee.Filter.inList("ADM2_CODE", codes)).getInfo()
        for f in info["features"]:
            p = f["properties"]
            features.append({"type": "Feature", "geometry": _clean(f["geometry"]),
                             "properties": {"ADM1_NAME": p["ADM1_NAME"], "ADM2_NAME": p["ADM2_NAME"],
                                            "ADM2_CODE": int(p["ADM2_CODE"])}})
        print(f"  [{start + len(codes)}/{len(roster)}] fetched ({len(info['features'])} in this batch)")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f, separators=(",", ":"))

    print(f"\nWrote {len(features)} districts -> {args.out} ({args.out.stat().st_size / 1e6:.1f} MB)")
    if len(features) != len(roster):
        print(f"[WARN] expected {len(roster)} districts, got {len(features)} — some may have failed to fetch.")


if __name__ == "__main__":
    main()
