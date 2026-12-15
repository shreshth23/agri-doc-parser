"""
Sync local MongoDB → MongoDB Atlas.

Copies agri_db.varieties and agri_db.locations from your local server
to the Atlas cluster.

Default behaviour: INSERT-ONLY — documents already in Atlas are left
untouched ($setOnInsert).  Add --force to replace existing docs instead.

Setup (one-time):
    1. Create a .env file at the project root with:
           ATLAS_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/
    2. Whitelist your IP in Atlas → Network Access.
    3. Create a database user with readWrite on agri_db.

Usage:
    python tools/sync_to_atlas.py                        # sync all (insert-only)
    python tools/sync_to_atlas.py --collection varieties # one collection
    python tools/sync_to_atlas.py --force                # also update existing docs
    python tools/sync_to_atlas.py --dry-run              # show counts, no write
"""

import argparse
import os
import re
import sys
import time
from pathlib import Path

from pymongo import MongoClient, UpdateOne
from pymongo.errors import BulkWriteError, ConnectionFailure
from pymongo.server_api import ServerApi

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# ── Config ────────────────────────────────────────────────────────────────────
LOCAL_URI   = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
ATLAS_URI   = os.environ.get("ATLAS_URI", "").strip().strip('"').strip("'")
DB_NAME     = "agri_db"
BATCH_SIZE  = 200   # documents per bulk-write batch

COLLECTIONS = [
    "varieties",
    "locations",
]


# ── Helpers ───────────────────────────────────────────────────────────────────
def _encode_uri_password(uri: str) -> str:
    """Percent-encode @ in the password so pymongo's URI parser doesn't misread it."""
    # Match  scheme://user:password@host  where password may contain literal @
    m = re.match(r'^(mongodb(?:\+srv)?://[^:]+:)(.+?)(@[^@]+)$', uri)
    if m:
        scheme_user, password, host = m.group(1), m.group(2), m.group(3)
        password = password.replace('@', '%40')
        return scheme_user + password + host
    return uri


def connect(uri: str, label: str) -> MongoClient:
    try:
        uri = _encode_uri_password(uri)
        kwargs = {"serverSelectionTimeoutMS": 15000}
        if uri.startswith("mongodb+srv"):
            kwargs["server_api"] = ServerApi("1")
        client = MongoClient(uri, **kwargs)
        client.admin.command("ping")
        return client
    except ConnectionFailure as e:
        print(f"ERROR: Cannot connect to {label}:\n  {e}")
        sys.exit(1)


def sync_collection(
    src_col,
    dst_col,
    dry_run: bool,
    force: bool,
) -> dict:
    src_count  = src_col.count_documents({})
    dst_before = dst_col.count_documents({})

    if dry_run:
        # Count how many local _ids are already in Atlas
        local_ids  = src_col.distinct("_id")
        atlas_ids  = set(dst_col.distinct("_id"))
        new_count  = sum(1 for _id in local_ids if _id not in atlas_ids)
        return {
            "src": src_count, "dst_before": dst_before,
            "new": new_count, "already_exist": src_count - new_count,
        }

    inserted = updated = skipped = 0
    batch: list[UpdateOne] = []
    processed = 0
    t0 = time.time()

    for doc in src_col.find({}):
        if force:
            # Replace existing docs too
            op = UpdateOne({"_id": doc["_id"]}, {"$set": {k: v for k, v in doc.items() if k != "_id"},
                                                  "$setOnInsert": {"_id": doc["_id"]}}, upsert=True)
        else:
            # Insert-only: $setOnInsert means the update is a no-op for existing docs
            op = UpdateOne({"_id": doc["_id"]}, {"$setOnInsert": doc}, upsert=True)

        batch.append(op)
        processed += 1

        if len(batch) >= BATCH_SIZE:
            result = dst_col.bulk_write(batch, ordered=False)
            inserted += result.upserted_count
            updated  += result.modified_count
            skipped  += len(batch) - result.upserted_count - result.modified_count
            batch.clear()
            elapsed = time.time() - t0
            print(
                f"    {processed}/{src_count}  "
                f"({processed/src_count*100:.0f}%)  "
                f"[{elapsed:.1f}s]",
                end="\r", flush=True,
            )

    if batch:
        result = dst_col.bulk_write(batch, ordered=False)
        inserted += result.upserted_count
        updated  += result.modified_count
        skipped  += len(batch) - result.upserted_count - result.modified_count

    print()
    dst_after = dst_col.count_documents({})

    return {
        "src":        src_count,
        "dst_before": dst_before,
        "dst_after":  dst_after,
        "inserted":   inserted,
        "updated":    updated,
        "skipped":    skipped,
    }


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Sync local MongoDB → Atlas")
    parser.add_argument(
        "--collection", "-c",
        help="Sync only this collection (default: all)",
        choices=COLLECTIONS,
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print counts only — do not write to Atlas",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Replace existing Atlas docs (default: skip docs already in Atlas)",
    )
    args = parser.parse_args()

    target_cols = [args.collection] if args.collection else COLLECTIONS

    print("Connecting to local MongoDB …")
    local_client = connect(LOCAL_URI,   "local MongoDB")
    print("Connecting to MongoDB Atlas …")
    if not ATLAS_URI:
        sys.exit("ATLAS_URI is not set. Add it to .env (see .env.example).")
    atlas_client = connect(ATLAS_URI,   "MongoDB Atlas")
    print()

    if args.dry_run:
        print("DRY RUN — no data will be written\n")

    local_db = local_client[DB_NAME]
    atlas_db = atlas_client[DB_NAME]

    overall_ok = True

    for col_name in target_cols:
        print(f"── {col_name} {'─'*(48-len(col_name))}")
        src_col = local_db[col_name]
        dst_col = atlas_db[col_name]

        try:
            stats = sync_collection(src_col, dst_col, dry_run=args.dry_run, force=args.force)
        except BulkWriteError as e:
            print(f"  BulkWriteError: {e.details}")
            overall_ok = False
            continue

        if args.dry_run:
            print(f"  Local        : {stats['src']} docs")
            print(f"  Atlas        : {stats['dst_before']} docs  (no changes written)")
            print(f"  Would insert : {stats['new']}   Already exist : {stats['already_exist']}")
        else:
            mode = "force (replace)" if args.force else "insert-only"
            print(f"  Mode         : {mode}")
            print(f"  Source       : {stats['src']} docs")
            print(f"  Atlas before : {stats['dst_before']}  ->  after : {stats['dst_after']}")
            print(f"  Inserted new : {stats['inserted']}   Updated : {stats['updated']}   Skipped : {stats['skipped']}")
        print()

    local_client.close()
    atlas_client.close()

    if overall_ok:
        print("Sync complete.")
    else:
        print("Sync finished with errors — check output above.")
        sys.exit(1)


if __name__ == "__main__":
    main()
