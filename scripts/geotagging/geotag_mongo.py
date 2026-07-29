"""
Geo-tag all varieties in MongoDB.

Reads from : agri_db.varieties
Writes to  : agri_db.locations  (same _id, so you can $lookup between collections)

For each variety it resolves:
  - applicant_state + applicant_district  → applicant_geo
  - states[] + districts[]                → suitability_states / suitability_districts

Matching uses GADM centroids + fuzzy string matching (see lookup.py).
Existing location documents are replaced (upsert), so re-running is safe.

Usage:
    python scripts/geotagging/geotag_mongo.py
"""

import sys
from pathlib import Path

# Allow running from any working directory
sys.path.insert(0, str(Path(__file__).parent))

from lookup import (
    INDIA_POINT,
    load_district_lookup,
    load_state_lookup,
    match_district,
    match_state,
    normalize,
)

from pymongo import MongoClient, ReplaceOne
from pymongo.errors import ConnectionFailure

# ── Config ────────────────────────────────────────────────────────────────────
MONGO_URI       = "mongodb://localhost:27017"
DB_NAME         = "agri_db"
SRC_COLLECTION  = "varieties"
DST_COLLECTION  = "locations"
BATCH_SIZE      = 100   # bulk-write batch size


# ── Build location document for one variety ───────────────────────────────────
def build_location_doc(
    variety: dict,
    state_lk: dict,
    dist_lk: dict,
) -> dict:
    """
    Construct a location document that mirrors the variety's _id.
    All geo fields use GeoJSON Point {type, coordinates:[lon,lat]}.
    """
    doc: dict = {"_id": variety["_id"]}

    # ── 1. Applicant geo ──────────────────────────────────────────────────────
    app_state_raw = variety.get("applicant_state") or ""
    app_dist_raw  = variety.get("applicant_district") or ""

    app_state_entry = match_state(app_state_raw, state_lk)
    app_dist_entry  = match_district(app_dist_raw, app_state_entry, dist_lk)

    doc["applicant_geo"] = {
        "raw_state":    app_state_raw  or None,
        "raw_district": app_dist_raw   or None,
        "state":        app_state_entry["name"]     if app_state_entry else None,
        "district":     app_dist_entry["district"]  if app_dist_entry  else None,
        "state_point":  app_state_entry["point"]    if app_state_entry else None,
        "district_point": app_dist_entry["point"]   if app_dist_entry  else None,
        "state_match":    app_state_entry.get("match_type") if app_state_entry else "unresolved",
        "district_match": app_dist_entry.get("match_type")  if app_dist_entry  else "unresolved",
    }

    # ── 2. Suitability states ─────────────────────────────────────────────────
    raw_states: list[str] = variety.get("states") or []
    suitability_states = []

    for raw in raw_states:
        if not raw:
            continue
        # Special case: "All India" → India centroid
        if normalize(raw) == "allindia":
            suitability_states.append({
                "raw":        raw,
                "name":       "All India",
                "point":      INDIA_POINT,
                "match_type": "special",
            })
            continue
        entry = match_state(raw, state_lk)
        if entry:
            suitability_states.append({
                "raw":        raw,
                "name":       entry["name"],
                "point":      entry["point"],
                "match_type": entry["match_type"],
            })
        else:
            suitability_states.append({
                "raw":        raw,
                "name":       None,
                "point":      None,
                "match_type": "unresolved",
            })

    # Split resolved (has valid point) from unresolved so the 2dsphere index
    # never sees null coordinates inside the array.
    doc["suitability_states"]            = [s for s in suitability_states if s["point"]]
    doc["suitability_states_unresolved"] = [s["raw"] for s in suitability_states if not s["point"]]

    # ── 3. Suitability districts ──────────────────────────────────────────────
    raw_districts: list[str] = variety.get("districts") or []

    # Build list of resolved state entries as context for district matching
    resolved_state_entries = [
        match_state(s, state_lk)
        for s in raw_states
        if s and normalize(s) != "allindia"
    ]
    resolved_state_entries = [e for e in resolved_state_entries if e]

    suitability_districts = []
    for raw in raw_districts:
        if not raw:
            continue
        # Try each resolved suitability state as context, pick best match
        best_entry  = None
        best_score  = 0.0
        for state_ctx in resolved_state_entries:
            entry = match_district(raw, state_ctx, dist_lk)
            if entry:
                score = float(entry["match_type"].split(":")[-1]) if ":" in entry["match_type"] else 1.0
                if score > best_score:
                    best_score = score
                    best_entry = entry
        # Fallback: global match with no state context
        if best_entry is None:
            best_entry = match_district(raw, None, dist_lk)

        suitability_districts.append({
            "raw":        raw,
            "district":   best_entry["district"]       if best_entry else None,
            "state":      best_entry["state"]          if best_entry else None,
            "point":      best_entry["point"]          if best_entry else None,
            "match_type": best_entry.get("match_type") if best_entry else "unresolved",
        })

    doc["suitability_districts"]            = [d for d in suitability_districts if d["point"]]
    doc["suitability_districts_unresolved"] = [d["raw"] for d in suitability_districts if not d["point"]]

    return doc


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    # Connect
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
        client.admin.command("ping")
    except ConnectionFailure:
        print(f"ERROR: Cannot connect to MongoDB at {MONGO_URI}")
        return

    db      = client[DB_NAME]
    src_col = db[SRC_COLLECTION]
    dst_col = db[DST_COLLECTION]

    print(f"Connected → {MONGO_URI}  |  {DB_NAME}")
    print(f"Source : {SRC_COLLECTION}  ({src_col.count_documents({})} records)")
    print(f"Target : {DST_COLLECTION}")
    print()

    # Drop stale locations so no partial docs with null points remain
    dst_col.drop()
    print(f"Dropped existing '{DST_COLLECTION}' collection (will be rebuilt).")

    # Load GADM lookup tables
    print("Loading GADM state lookup ...", end=" ", flush=True)
    state_lk = load_state_lookup()
    print(f"{len(state_lk)} states")

    print("Loading GADM district lookup ...", end=" ", flush=True)
    dist_lk = load_district_lookup()
    print(f"{len(dist_lk)} districts")
    print()

    # Create 2dsphere indexes for spatial queries
    dst_col.create_index([("applicant_geo.state_point",    "2dsphere")], sparse=True)
    dst_col.create_index([("applicant_geo.district_point", "2dsphere")], sparse=True)
    dst_col.create_index([("suitability_states.point",     "2dsphere")], sparse=True)

    # Process in batches
    total = src_col.count_documents({})
    processed = resolved_app = resolved_suit = unresolved = 0
    batch: list[ReplaceOne] = []

    for variety in src_col.find({}):
        loc_doc = build_location_doc(variety, state_lk, dist_lk)

        # Track resolution stats
        ag = loc_doc["applicant_geo"]
        if ag["state_point"]:
            resolved_app += 1

        suit_resolved = sum(1 for s in loc_doc["suitability_states"] if s["point"])
        suit_total    = len(loc_doc["suitability_states"])
        if suit_total > 0 and suit_resolved == suit_total:
            resolved_suit += 1
        elif suit_total > 0 and suit_resolved == 0:
            unresolved += 1

        batch.append(ReplaceOne({"_id": loc_doc["_id"]}, loc_doc, upsert=True))
        processed += 1

        if len(batch) >= BATCH_SIZE:
            dst_col.bulk_write(batch, ordered=False)
            batch.clear()
            print(f"  ... {processed}/{total}", end="\r", flush=True)

    if batch:
        dst_col.bulk_write(batch, ordered=False)

    print(f"\nDone.")
    print("=" * 50)
    print(f"  Total processed          : {processed}")
    print(f"  Applicant geo resolved   : {resolved_app}/{processed}")
    print(f"  Suitability fully tagged : {resolved_suit}/{processed}")
    print(f"  Suitability unresolved   : {unresolved}/{processed}")
    print(f"  Docs in {DST_COLLECTION:16s}  : {dst_col.count_documents({})}")
    print("=" * 50)

    client.close()


if __name__ == "__main__":
    main()
