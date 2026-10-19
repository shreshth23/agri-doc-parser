"""
Geo-tag human applicants and write to agri_db.locations.

Resolution hierarchy (most → least precise):
  1. Village centroid  — from Village_pan_India.geojson (streamed)
  2. Tehsil centroid   — from SOI_tehsil.geojson
  3. District centroid — from District_pan_india.geojson
  4. State centroid    — from State_pan_india.geojson

Village disambiguation (multiple villages share the same name): picks the
candidate whose centroid is closest to the known district/state centroid.
No Shapely required — pure Python only.

Usage:
    python -m tools.add_applicant_village_points
"""

from __future__ import annotations

import html
import json
import math
import re
from dataclasses import dataclass
from json import JSONDecodeError
from pathlib import Path
from typing import Any, Iterator

from pymongo import MongoClient, ReplaceOne

from .pan_lookup import (
    _iter_positions,
    load_district_lookup,
    load_state_lookup,
    load_tehsil_lookup,
    match_district,
    match_state,
    match_tehsil,
    normalize,
)

# ── Config ────────────────────────────────────────────────────────────────────
MONGO_URI  = "mongodb://localhost:27017"
DB_NAME    = "agri_db"
SRC_COL    = "varieties"
DST_COL    = "locations"
BATCH_SIZE = 200
STREAM_CHUNK = 8 * 1024 * 1024

ROOT           = Path(__file__).resolve().parent.parent
VILLAGE_SOURCE = ROOT / "geodata" / "Village_pan_India.geojson"

# ── Address parsing ───────────────────────────────────────────────────────────
_STOP = {"po", "p o", "post", "ps", "dist", "district", "tehsil", "taluka", "tal", "block"}

_PAT_VPO     = re.compile(r"\bVillage\s*&\s*(?:Post|P\.?O\.?)\s*[:\-]?\s*([^,;]+)",           re.IGNORECASE)
_PAT_VILLAGE = re.compile(r"\b(?:Village|Vill\.?|VPO|Gram)\s*[:\-]?\s*([^,;&]+)",             re.IGNORECASE)
_PAT_TEHSIL  = re.compile(r"\b(?:Tehsil|Tahsil|Taluka|Tal\.?|Sub-Tehsil|Block|Tq)\s*[:\-]?\s*([^,;()\-]+)", re.IGNORECASE)


def _clean(v: str | None) -> str | None:
    if not v:
        return None
    text = re.sub(
        r"\b(?:PO|P\.O\.|Post|PS|Dist\.?|District|Tehsil|Tahsil|Taluka|Tal\.?|Block)\b.*$",
        "", v, flags=re.IGNORECASE,
    )
    text = text.strip(" .:-()[]")
    return text if text and text.lower() not in _STOP else None


def extract_hints(address: str) -> dict[str, str | None]:
    text = html.unescape(address or "")

    # "Village & PO Thaina" / "Village & Post Thaina"
    m = _PAT_VPO.search(text)
    village = _clean(m.group(1)) if m else None

    # Generic "Village: X" / "Vill. X"
    if not village:
        m = _PAT_VILLAGE.search(text)
        village = _clean(m.group(1)) if m else None

    m = _PAT_TEHSIL.search(text)
    tehsil = _clean(m.group(1)) if m else None

    return {"village": village, "tehsil": tehsil}


# ── Village GeoJSON streaming ─────────────────────────────────────────────────
@dataclass
class VillageEntry:
    name: str
    lon:  float
    lat:  float


def _village_centroid(geometry: dict[str, Any]) -> tuple[float, float] | None:
    try:
        positions = [p for p in _iter_positions(geometry) if p and len(p) >= 2]
        if not positions:
            return None
        lon = sum(float(p[0]) for p in positions) / len(positions)
        lat = sum(float(p[1]) for p in positions) / len(positions)
        return round(lon, 6), round(lat, 6)
    except Exception:
        return None


def _iter_features(path: Path) -> Iterator[dict[str, Any]]:
    decoder   = json.JSONDecoder()
    buffer    = ""
    in_feats  = False
    with path.open("r", encoding="utf-8") as fh:
        while True:
            chunk = fh.read(STREAM_CHUNK)
            if not chunk:
                break
            buffer += chunk
            if not in_feats:
                idx = buffer.find('"features"')
                if idx == -1:
                    buffer = buffer[-4096:]
                    continue
                start = buffer.find("[", idx)
                if start == -1:
                    continue
                buffer  = buffer[start + 1:]
                in_feats = True
            while True:
                buffer = buffer.lstrip()
                if not buffer:
                    break
                if buffer[0] == "]":
                    return
                if buffer[0] == ",":
                    buffer = buffer[1:]
                    continue
                try:
                    feat, end = decoder.raw_decode(buffer)
                except JSONDecodeError:
                    break
                yield feat
                buffer = buffer[end:]


def load_village_index(target_names: set[str]) -> dict[str, list[VillageEntry]]:
    index:    dict[str, list[VillageEntry]] = {}
    seen_ids: set[str] = set()
    scanned   = 0

    print(f"Scanning {VILLAGE_SOURCE.name} for {len(target_names)} name(s)...")
    for feat in _iter_features(VILLAGE_SOURCE):
        scanned += 1
        if scanned % 50_000 == 0:
            matched = sum(len(v) for v in index.values())
            print(f"  {scanned:,} scanned · {matched} polygons matched so far")

        props = feat.get("properties") or {}
        geom  = feat.get("geometry")  or {}
        fid   = str(feat.get("id") or props.get("uid") or props.get("vill_code") or "")

        raw_names = [
            props[k] for k in ("name", "name_1")
            if isinstance(props.get(k), str) and props[k].strip()
        ]
        if not {normalize(n) for n in raw_names}.intersection(target_names):
            continue
        if fid and fid in seen_ids:
            continue
        if fid:
            seen_ids.add(fid)

        pt = _village_centroid(geom)
        if not pt:
            continue
        lon, lat = pt

        for raw in raw_names:
            norm = normalize(raw)
            if norm in target_names:
                index.setdefault(norm, []).append(VillageEntry(name=raw, lon=lon, lat=lat))

    matched = sum(len(v) for v in index.values())
    print(f"  done. {scanned:,} features scanned · {len(index)} names matched · {matched} total polygons")
    return index


# ── Village disambiguation ────────────────────────────────────────────────────
def _deg_dist(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    return math.sqrt((lon1 - lon2) ** 2 + (lat1 - lat2) ** 2)


def pick_best_village(
    candidates: list[VillageEntry],
    ref_lon: float | None,
    ref_lat: float | None,
) -> VillageEntry | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    if ref_lon is None or ref_lat is None:
        return None  # ambiguous with no reference point
    return min(candidates, key=lambda v: _deg_dist(v.lon, v.lat, ref_lon, ref_lat))


# ── Build one location document ───────────────────────────────────────────────
def build_location_doc(
    record:        dict[str, Any],
    state_lk:     dict,
    dist_lk:      dict,
    tehsil_lk:    dict,
    village_idx:  dict[str, list[VillageEntry]],
) -> dict[str, Any] | None:
    if record.get("applicant_is_human") is not True:
        return None

    raw_state    = (record.get("applicant_state")    or "").strip()
    raw_district = (record.get("applicant_district") or "").strip()
    hints        = extract_hints(record.get("applicant_address") or "")
    raw_village  = hints["village"]
    raw_tehsil   = hints["tehsil"]

    state_entry    = match_state(raw_state,       state_lk)                    if raw_state    else None
    district_entry = match_district(raw_district, state_entry, dist_lk)        if raw_district else None
    tehsil_entry   = match_tehsil(raw_tehsil,     raw_district, tehsil_lk)     if raw_tehsil   else None

    # Reference point for village disambiguation (district centroid preferred)
    ref_lon = ref_lat = None
    ref = (district_entry or state_entry or {}).get("point")
    if ref:
        ref_lon, ref_lat = ref["coordinates"]

    # Resolve at finest available level
    village_candidates = village_idx.get(normalize(raw_village), []) if raw_village else []
    best_village       = pick_best_village(village_candidates, ref_lon, ref_lat)

    # For village: store point only (small area, single point is precise enough).
    # For tehsil/district/state: store both the centroid point AND the full boundary
    # polygon so climate data can be averaged over the entire area.
    if best_village:
        point       = {"type": "Point", "coordinates": [best_village.lon, best_village.lat]}
        boundary    = None
        point_level = "village"
    elif tehsil_entry:
        point       = tehsil_entry["point"]
        boundary    = tehsil_entry.get("geometry")
        point_level = "tehsil"
    elif district_entry:
        point       = district_entry["point"]
        boundary    = district_entry.get("geometry")
        point_level = "district"
    elif state_entry:
        point       = state_entry["point"]
        boundary    = state_entry.get("geometry")
        point_level = "state"
    else:
        point       = None
        boundary    = None
        point_level = "unresolved"

    return {
        "_id": record["_id"],
        "applicant_geo": {
            "point":        point,
            "boundary":     boundary,
            "point_level":  point_level,
            "village":      best_village.name          if best_village   else None,
            "tehsil":       tehsil_entry["tehsil"]     if tehsil_entry   else None,
            "district":     district_entry["district"] if district_entry else None,
            "state":        state_entry["name"]        if state_entry    else None,
            "raw_village":  raw_village  or None,
            "raw_tehsil":   raw_tehsil   or None,
            "raw_district": raw_district or None,
            "raw_state":    raw_state    or None,
        },
    }


# ── Public API ────────────────────────────────────────────────────────────────

def run_geotagging(src_col, dst_col) -> dict:
    """
    Geo-tag all human applicants in *src_col* and write to *dst_col*.
    Returns counts dict: {village, tehsil, district, state, unresolved}.
    """
    print("Loading state lookup ...",    end=" ", flush=True); state_lk  = load_state_lookup();    print(f"{len(state_lk)} states")
    print("Loading district lookup ...", end=" ", flush=True); dist_lk   = load_district_lookup(); print(f"{len(dist_lk)} districts")
    print("Loading tehsil lookup ...",   end=" ", flush=True); tehsil_lk = load_tehsil_lookup();   print(f"{len(tehsil_lk)} tehsils")
    print()

    records = list(src_col.find({"applicant_is_human": True}))
    print(f"Human applicants: {len(records)}\n")

    target_names: set[str] = set()
    for r in records:
        h = extract_hints(r.get("applicant_address") or "")
        if h["village"]:
            target_names.add(normalize(h["village"]))

    village_idx: dict[str, list[VillageEntry]] = {}
    if target_names:
        village_idx = load_village_index(target_names)
    else:
        print("No village candidates extracted — skipping village scan.")
    print()

    counts: dict[str, int] = {"village": 0, "tehsil": 0, "district": 0, "state": 0, "unresolved": 0}
    batch: list[ReplaceOne] = []

    for idx, record in enumerate(records, start=1):
        doc = build_location_doc(record, state_lk, dist_lk, tehsil_lk, village_idx)
        if doc is None:
            continue
        ag    = doc["applicant_geo"]
        level = ag["point_level"]
        counts[level] = counts.get(level, 0) + 1
        print(
            f"  [{idx:>3}] {level:<10}  "
            f"village={ag['village']!r:<22} district={ag['district']!r:<20} "
            f"state={ag['state']!r:<25}  pt={ag['point']}"
        )
        batch.append(ReplaceOne({"_id": doc["_id"]}, doc, upsert=True))
        if len(batch) >= BATCH_SIZE:
            dst_col.bulk_write(batch, ordered=False)
            batch.clear()

    if batch:
        dst_col.bulk_write(batch, ordered=False)

    print()
    print("=" * 60)
    for level in ("village", "tehsil", "district", "state", "unresolved"):
        print(f"  {level:<12}: {counts[level]}")
    print(f"  {'total':<12}: {sum(counts.values())}")
    print("=" * 60)
    return counts


# ── Standalone entry point ────────────────────────────────────────────────────

def main() -> int:
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
        client.admin.command("ping")
    except Exception as exc:
        print(f"ERROR: Cannot connect to MongoDB: {exc}")
        return 1

    src_col = client[DB_NAME][SRC_COL]
    dst_col = client[DB_NAME][DST_COL]
    print(f"Connected -> {MONGO_URI}  |  {DB_NAME}\n")

    run_geotagging(src_col, dst_col)
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
