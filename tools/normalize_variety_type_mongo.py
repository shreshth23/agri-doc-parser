"""
Normalize variety_type and classification fields in MongoDB variety documents.

variety_type canonical values : "New", "Farmer", "Extant (VCK)"
classification canonical values: "Typical", "Hybrid", "Parental Line"

Usage:
    python tools/normalize_variety_type_mongo.py            # dry-run
    python tools/normalize_variety_type_mongo.py --apply

Or call run_normalize_variety_type(col) from another script.
"""

import argparse
import re
import sys
from pathlib import Path

from pymongo import MongoClient, UpdateOne
from pymongo.errors import ConnectionFailure

MONGO_URI  = "mongodb://localhost:27017"
DB_NAME    = "agri_db"
COLLECTION = "varieties"
BATCH_SIZE = 500


# ── Canonical maps ─────────────────────────────────────────────────────────────

def _norm(s: str) -> str:
    """Strip punctuation/spaces and lowercase for matching."""
    return re.sub(r"[^a-z]", "", s.lower())


# Anything whose normalised form matches a key → mapped to the canonical value.
_VARIETY_TYPE_MAP: dict[str, str] = {
    # Farmer variants
    "farmer":               "Farmer",
    "farmersvariety":       "Farmer",
    "farmervariety":        "Farmer",
    "farmerright":          "Farmer",
    "farmersright":         "Farmer",
    "farmerregistered":     "Farmer",
    # New variants
    "new":                  "New",
    "newvariety":           "New",
    # Extant / VCK variants
    "extant":               "Extant (VCK)",
    "extantvck":            "Extant (VCK)",
    "extantvariable":       "Extant (VCK)",
    "vck":                  "Extant (VCK)",
    "extantnotified":       "Extant (VCK)",
    "extantvariety":        "Extant (VCK)",
    "essentially":          "Extant (VCK)",   # truncated "Essentially Derived"
    "essentiallyderived":   "Extant (VCK)",
    "edv":                  "Extant (VCK)",
}

_CLASSIFICATION_MAP: dict[str, str] = {
    # Typical variants
    "typical":              "Typical",
    "typicalvariety":       "Typical",
    "open":                 "Typical",
    "openpollinated":       "Typical",
    "op":                   "Typical",
    # Hybrid variants
    "hybrid":               "Hybrid",
    "hybridvariety":        "Hybrid",
    "f":                    "Hybrid",   # "F1" often truncated
    "f1":                   "Hybrid",
    "f1hybrid":             "Hybrid",
    # Parental Line variants
    "parentalline":         "Parental Line",
    "inbred":               "Parental Line",
    "inbredline":           "Parental Line",
    "inbredparentalline":   "Parental Line",
    "parentallinehybrid":   "Parental Line",
    "malesterileline":      "Parental Line",
    "restorerline":         "Parental Line",
    "maintainerline":       "Parental Line",
}


def _normalize_field(value, canon_map: dict[str, str]):
    """Return canonical string if value matches, else return value unchanged."""
    if not isinstance(value, str) or not value.strip():
        return value, False
    key = _norm(value.strip())
    canonical = canon_map.get(key)
    if canonical and canonical != value:
        return canonical, True
    return value, False


# ── Core ───────────────────────────────────────────────────────────────────────

def run_normalize_variety_type(col) -> dict:
    """
    Normalize variety_type and classification fields on every document in col.
    Returns {"total": int, "changed": int}.
    """
    total = changed = 0
    batch: list[UpdateOne] = []

    for doc in col.find({}, {"variety_type": 1, "classification": 1}):
        total += 1
        updates = {}

        vt_new, vt_changed = _normalize_field(doc.get("variety_type"), _VARIETY_TYPE_MAP)
        if vt_changed:
            updates["variety_type"] = vt_new

        cl_new, cl_changed = _normalize_field(doc.get("classification"), _CLASSIFICATION_MAP)
        if cl_changed:
            updates["classification"] = cl_new

        if not updates:
            continue

        changed += 1
        batch.append(UpdateOne({"_id": doc["_id"]}, {"$set": updates}))
        if len(batch) >= BATCH_SIZE:
            col.bulk_write(batch, ordered=False)
            batch.clear()

    if batch:
        col.bulk_write(batch, ordered=False)

    return {"total": total, "changed": changed}


# ── Standalone entry point ────────────────────────────────────────────────────

def _parse_args():
    p = argparse.ArgumentParser(description="Normalize variety_type and classification in MongoDB.")
    p.add_argument("--mongo-uri",  default=MONGO_URI)
    p.add_argument("--db",         default=DB_NAME)
    p.add_argument("--collection", default=COLLECTION)
    p.add_argument("--apply", action="store_true",
                   help="Write changes. Without this flag runs as dry-run.")
    return p.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        client = MongoClient(args.mongo_uri, serverSelectionTimeoutMS=3000)
        client.admin.command("ping")
    except ConnectionFailure:
        print(f"ERROR: Cannot connect to MongoDB at {args.mongo_uri}")
        return 1

    col = client[args.db][args.collection]

    if not args.apply:
        total = changed = 0
        for doc in col.find({}, {"variety_type": 1, "classification": 1}):
            total += 1
            _, vt = _normalize_field(doc.get("variety_type"),   _VARIETY_TYPE_MAP)
            _, cl = _normalize_field(doc.get("classification"),  _CLASSIFICATION_MAP)
            if vt or cl:
                changed += 1
        print("=" * 50)
        print(f"Documents checked : {total}")
        print(f"Would change      : {changed}")
        print("Mode              : dry-run — re-run with --apply to write")
        print("=" * 50)
        client.close()
        return 0

    stats = run_normalize_variety_type(col)
    print("=" * 50)
    print(f"Documents checked : {stats['total']}")
    print(f"Documents changed : {stats['changed']}")
    print("Mode              : applied")
    print("=" * 50)
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
