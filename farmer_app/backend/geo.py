"""District and state outlines for the map, small enough for a phone.

geodata/SOI_district_india.geojson is 19 MB. This simplifies each district
(about 1 km tolerance), rounds coordinates, dissolves districts into state
outlines, and names every district the way the climate data does, so a click
on the map gives a name /api/recommend accepts. Built once, then read from
cache/ (delete the file to rebuild).
"""

from __future__ import annotations

import json
from pathlib import Path

from shapely.geometry import MultiPolygon, mapping, shape
from shapely.ops import unary_union

TOLERANCE = 0.01   # degrees, about 1 km
DECIMALS = 3


def _round(coords):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], DECIMALS), round(coords[1], DECIMALS)]
    return [_round(c) for c in coords]


def _feature(geom, props: dict) -> dict:
    g = mapping(geom)
    return {"type": "Feature", "properties": props,
            "geometry": {"type": g["type"], "coordinates": _round(g["coordinates"])}}


def _drop_specks(geom, tol: float):
    """Keep a multipolygon's real parts; islands smaller than a few pixels go
    (the largest part always stays, so small island districts keep a shape)."""
    if geom.geom_type != "MultiPolygon":
        return geom
    parts = [p for p in geom.geoms if p.area > tol * tol * 4] or [max(geom.geoms, key=lambda p: p.area)]
    return MultiPolygon(parts) if len(parts) > 1 else parts[0]


def build(src: Path, name_of_code: dict[int, str]) -> dict:
    data = json.loads(src.read_text(encoding="utf-8"))
    districts, by_state = [], {}
    for feat in data["features"]:
        p = feat["properties"]
        geom = shape(feat["geometry"]).buffer(0)
        code = int(p["ADM2_CODE"])
        simple = _drop_specks(geom.simplify(TOLERANCE, preserve_topology=True), TOLERANCE)
        districts.append(_feature(simple, {"d": name_of_code.get(code), "s": p["ADM1_NAME"], "c": code}))
        by_state.setdefault(p["ADM1_NAME"], []).append(simple.buffer(TOLERANCE / 2))   # closes slivers between districts
    states = [_feature(_drop_specks(unary_union(geoms).buffer(-TOLERANCE / 2)
                                    .simplify(TOLERANCE * 2, preserve_topology=True), TOLERANCE * 2), {"s": s})
              for s, geoms in by_state.items()]
    return {"districts": {"type": "FeatureCollection", "features": districts},
            "states": {"type": "FeatureCollection", "features": states}}


def load(src: Path, cache: Path, name_of_code: dict[int, str]) -> bytes:
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(build(src, name_of_code), separators=(",", ":")), encoding="utf-8")
    return cache.read_bytes()
