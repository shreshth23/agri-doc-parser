"""
Add normalized Indian state names to MongoDB variety documents.

Writes new fields alongside the originals:
  - states_normalized          list[str]
  - applicant_state_normalized str | None
  - states_unresolved          list[str]

Uses pan_lookup (SOI boundary data) — no GADM files required.

Standalone usage:
    python tools/normalize_states_mongo.py            # dry-run
    python tools/normalize_states_mongo.py --apply    # write to DB

Or call run_normalize(col) from another script.
"""

import argparse
from pathlib import Path
from typing import Any

from pymongo import MongoClient, UpdateOne
from pymongo.errors import ConnectionFailure

# pan_lookup lives in the same tools/ directory
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root, so tools.* resolves

from tools.pan_lookup import load_state_lookup, match_state, normalize, STATE_ALIASES  # noqa: E402

MONGO_URI  = "mongodb://localhost:27017"
DB_NAME    = "agri_db"
COLLECTION = "varieties"
BATCH_SIZE = 500

# "All India" is a valid variety-data concept (nation-wide release) but
# pan_lookup maps "allindia" → None (no geotag polygon). Keep it as a display
# value in the varieties states_normalized list.
SPECIAL_STATE_NAMES: dict[str, str] = {
    "allindia":     "All India",
    "entirecountry":"All India",
    "wholecountry": "All India",
    "panindia":     "All India",
    "ladakh":       "Ladakh",
}


# ── Core normalization helpers ────────────────────────────────────────────────

def _split_state_string(value: str) -> list[str]:
    pieces = []
    for part in value.replace("&", ",").replace("/", ",").split(","):
        cleaned = part.strip()
        if cleaned:
            pieces.append(cleaned)
    return pieces


def _normalize_one(raw: Any, state_lookup: dict) -> tuple[Any, bool]:
    """Return (normalized_name, resolved). normalized_name may be None (drop)."""
    if raw is None:
        return None, True
    if not isinstance(raw, str):
        return raw, False

    stripped = raw.strip()
    if not stripped:
        return stripped, True

    norm = normalize(stripped)

    # Override before pan_lookup aliases so "All India" / "Ladakh" are kept
    special = SPECIAL_STATE_NAMES.get(norm)
    if special is not None:
        return special, True

    if norm in STATE_ALIASES:
        canonical = STATE_ALIASES[norm]
        return canonical, True  # may be None → caller drops it

    match = match_state(stripped, state_lookup)
    if not match:
        return raw, False  # unrecognized — return unchanged

    return match["name"], True


def _normalize_list(raw_states: Any, state_lookup: dict) -> tuple[list[Any], list[str]]:
    """Normalize a states field; returns (normalized_list, unresolved_list)."""
    if raw_states is None:
        return [], []

    if isinstance(raw_states, str):
        states = _split_state_string(raw_states)
    elif isinstance(raw_states, list):
        states = raw_states
    else:
        return [], [str(raw_states)]

    result: list[Any] = []
    unresolved: list[str] = []
    seen: set[str] = set()

    for state in states:
        normalized, resolved = _normalize_one(state, state_lookup)
        if normalized is None:
            if not resolved:
                unresolved.append(str(state))
            continue
        if not resolved:
            unresolved.append(str(state))
        key = normalize(str(normalized))
        if key and key not in seen:
            result.append(normalized)
            seen.add(key)

    return result, unresolved


def _build_update(doc: dict, state_lookup: dict) -> tuple[dict, bool]:
    states_normalized, states_unresolved = _normalize_list(doc.get("states"), state_lookup)
    applicant_state_normalized, applicant_resolved = _normalize_one(
        doc.get("applicant_state"), state_lookup
    )

    unresolved = list(states_unresolved)
    if not applicant_resolved:
        unresolved.append(str(doc.get("applicant_state")))

    new_values = {
        "states_normalized":          states_normalized,
        "applicant_state_normalized": applicant_state_normalized,
        "states_unresolved":          sorted(set(unresolved)),
    }
    changed = any(doc.get(k) != v for k, v in new_values.items())
    return new_values, changed


# ── Public API ────────────────────────────────────────────────────────────────

def run_normalize(col, state_lookup: dict | None = None) -> dict:
    """
    Normalize state fields on every document in *col*.
    Returns {"total": int, "changed": int, "unresolved_docs": int}.
    """
    if state_lookup is None:
        state_lookup = load_state_lookup()

    total = changed = unresolved_docs = 0
    batch: list[UpdateOne] = []

    for doc in col.find({}):
        total += 1
        new_values, doc_changed = _build_update(doc, state_lookup)
        if new_values["states_unresolved"]:
            unresolved_docs += 1
        if not doc_changed:
            continue
        changed += 1
        batch.append(UpdateOne({"_id": doc["_id"]}, {"$set": new_values}))
        if len(batch) >= BATCH_SIZE:
            col.bulk_write(batch, ordered=False)
            batch.clear()

    if batch:
        col.bulk_write(batch, ordered=False)

    return {"total": total, "changed": changed, "unresolved_docs": unresolved_docs}


# ── Standalone entry point ────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Normalize state names in MongoDB variety docs.")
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

    col          = client[args.db][args.collection]
    state_lookup = load_state_lookup()

    if not args.apply:
        # Dry-run: count without writing
        total = changed = unresolved_docs = 0
        for doc in col.find({}):
            total += 1
            new_values, doc_changed = _build_update(doc, state_lookup)
            if new_values["states_unresolved"]:
                unresolved_docs += 1
            if doc_changed:
                changed += 1
        print("=" * 50)
        print(f"Documents checked : {total}")
        print(f"Would change      : {changed}")
        print(f"With unresolved   : {unresolved_docs}")
        print("Mode              : dry-run — re-run with --apply to write")
        print("=" * 50)
        client.close()
        return 0

    stats = run_normalize(col, state_lookup)
    print("=" * 50)
    print(f"Documents checked : {stats['total']}")
    print(f"Documents changed : {stats['changed']}")
    print(f"With unresolved   : {stats['unresolved_docs']}")
    print("Mode              : applied")
    print("=" * 50)
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
