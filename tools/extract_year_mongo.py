"""
Backfill the `year` field on MongoDB variety documents from source_pdf.

Uses the same regex as tools/extract_year.py (the local-JSON backfill tool)
so documents pushed before `year` existed line up with freshly-extracted ones.

Standalone usage:
    python tools/extract_year_mongo.py            # dry-run
    python tools/extract_year_mongo.py --apply    # write to DB

Or call run_extract_year(col) from another script (run.py does this as part
of push_to_mongo, so newly-pushed batches get backfilled defensively too).
"""

import argparse
from pathlib import Path

from pymongo import MongoClient, UpdateOne
from pymongo.errors import ConnectionFailure

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract_year import extract_year_from_source_pdf  # noqa: E402

MONGO_URI  = "mongodb://localhost:27017"
DB_NAME    = "agri_db"
COLLECTION = "varieties"
BATCH_SIZE = 500


def _needs_update(doc: dict) -> tuple[bool, int | None]:
    """Return (changed, new_year) for a document that is missing `year`."""
    if doc.get("year") is not None:
        return False, doc.get("year")
    year = extract_year_from_source_pdf(doc.get("source_pdf"))
    return year is not None, year


# ── Public API ────────────────────────────────────────────────────────────────

def run_extract_year(col) -> dict:
    """
    Backfill `year` on every document in *col* missing it.
    Returns {"total": int, "changed": int, "unresolved": int}.
    """
    total = changed = unresolved = 0
    batch: list[UpdateOne] = []

    for doc in col.find({}):
        total += 1
        needs_update, year = _needs_update(doc)
        if doc.get("year") is None and year is None:
            unresolved += 1
        if not needs_update:
            continue
        changed += 1
        batch.append(UpdateOne({"_id": doc["_id"]}, {"$set": {"year": year}}))
        if len(batch) >= BATCH_SIZE:
            col.bulk_write(batch, ordered=False)
            batch.clear()

    if batch:
        col.bulk_write(batch, ordered=False)

    return {"total": total, "changed": changed, "unresolved": unresolved}


# ── Standalone entry point ────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Backfill `year` in MongoDB variety docs from source_pdf.")
    p.add_argument("--mongo-uri",   default=MONGO_URI)
    p.add_argument("--db",          default=DB_NAME)
    p.add_argument("--collection",  default=COLLECTION)
    p.add_argument("--apply", action="store_true",
                   help="Write changes. Without this flag, only counts are shown (dry-run).")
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
        total = changed = unresolved = 0
        for doc in col.find({}):
            total += 1
            needs_update, year = _needs_update(doc)
            if doc.get("year") is None and year is None:
                unresolved += 1
            if needs_update:
                changed += 1
        print("=" * 50)
        print(f"Documents checked : {total}")
        print(f"Would change      : {changed}")
        print(f"Unresolved        : {unresolved}")
        print("Mode              : dry-run — re-run with --apply to write")
        print("=" * 50)
        client.close()
        return 0

    stats = run_extract_year(col)
    print("=" * 50)
    print(f"Documents checked : {stats['total']}")
    print(f"Documents changed : {stats['changed']}")
    print(f"Unresolved        : {stats['unresolved']}")
    print("Mode              : applied")
    print("=" * 50)
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
