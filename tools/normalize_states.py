"""
Normalize Indian state names in extracted JSON files.

By default this is a dry run. Use --in-place to update files, or --output-dir
to write normalized copies elsewhere.

Usage:
    python tools/normalize_states.py
    python tools/normalize_states.py --in-place
    python tools/normalize_states.py --input json/2025_dec.json --output-dir json_normalized
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
JSON_DIR = ROOT / "json"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root, so tools.* resolves

from tools.pan_lookup import load_state_lookup, match_state, normalize, STATE_ALIASES  # noqa: E402


# "All India" is a valid variety-data value; pan_lookup maps it to None for
# geotagging purposes, so we override it here to preserve the display name.
SPECIAL_STATE_NAMES = {
    "allindia": "All India",
    "ladakh":   "Ladakh",
}


def split_state_string(value: str) -> list[str]:
    """Convert a comma/slash separated state string to a list of names."""
    pieces = []
    for part in value.replace("&", ",").replace("/", ",").split(","):
        cleaned = part.strip()
        if cleaned:
            pieces.append(cleaned)
    return pieces


def normalize_state_name(raw: Any, state_lookup: dict) -> tuple[Any, bool, bool]:
    """
    Return (normalized_value, changed, resolved).

    normalized_value is None when the raw value is a recognized non-state
    (a zone label, an out-of-domain UT, a leaked district name with no
    state alias, etc.) — callers should drop it, not keep the raw junk string.

    Unresolved (truly unrecognized) values are returned unchanged so the
    script does not erase uncertain geography.
    """
    if raw is None:
        return None, False, True
    if not isinstance(raw, str):
        return raw, False, False

    stripped = raw.strip()
    if not stripped:
        return stripped, stripped != raw, True

    norm = normalize(stripped)

    special = SPECIAL_STATE_NAMES.get(norm)
    if special:
        return special, special != raw, True

    # Check the shared alias dict directly (not just via match_state) so we
    # can tell "known non-geographic value, drop it" (alias maps to None)
    # apart from "couldn't match at all" (alias key absent entirely).
    if norm in STATE_ALIASES:
        canonical = STATE_ALIASES[norm]
        if canonical is None:
            return None, True, True  # deliberate drop, not a failure
        return canonical, canonical != raw, True

    match = match_state(stripped, state_lookup)
    if not match:
        return raw, False, False

    canonical = match["name"]
    return canonical, canonical != raw, True


def normalize_state_list(raw_states: Any, state_lookup: dict) -> tuple[Any, int, list[str]]:
    """Normalize a states field while preserving order, dropping recognized
    junk values, and removing duplicates."""
    if raw_states is None:
        return [], 0, []

    if isinstance(raw_states, str):
        states = split_state_string(raw_states)
    elif isinstance(raw_states, list):
        states = raw_states
    else:
        return raw_states, 0, [str(raw_states)]

    normalized_states = []
    seen = set()
    changes = 0
    unresolved = []

    for state in states:
        normalized, changed, resolved = normalize_state_name(state, state_lookup)
        if normalized is None:
            # Deliberately dropped (zone label, out-of-domain UT, etc.) —
            # not added to the output list, not flagged as unresolved.
            if resolved:
                changes += 1
            else:
                unresolved.append(str(state))
            continue
        if changed:
            changes += 1
        if not resolved:
            unresolved.append(str(state))

        key = normalize(str(normalized))
        if key and key not in seen:
            normalized_states.append(normalized)
            seen.add(key)

    if isinstance(raw_states, str):
        changes += 1

    return normalized_states, changes, unresolved


def normalize_record(record: dict, state_lookup: dict) -> tuple[int, list[str]]:
    """Normalize state fields in one variety record."""
    changes = 0
    unresolved = []

    if "states" in record:
        states, state_changes, state_unresolved = normalize_state_list(
            record.get("states"),
            state_lookup,
        )
        record["states"] = states
        changes += state_changes
        unresolved.extend(state_unresolved)

    if "applicant_state" in record:
        applicant_state, changed, resolved = normalize_state_name(
            record.get("applicant_state"),
            state_lookup,
        )
        record["applicant_state"] = applicant_state
        if changed:
            changes += 1
        if not resolved:
            unresolved.append(str(record.get("applicant_state")))

    return changes, unresolved


def load_records(path: Path) -> list[dict]:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError(f"{path} must contain a JSON list")
    return records


def write_records(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def collect_inputs(input_path: Path) -> list[Path]:
    if input_path.is_dir():
        return sorted(input_path.glob("*.json"))
    return [input_path]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normalize state names in extracted PVJ JSON records.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=JSON_DIR,
        help="JSON file or directory of JSON files. Default: json/",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Overwrite the input JSON files with normalized state names.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Write normalized files to this directory instead of overwriting.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.in_place and args.output_dir:
        print("ERROR: Use either --in-place or --output-dir, not both.")
        return 2

    input_path = args.input.resolve()
    files = collect_inputs(input_path)
    if not files:
        print(f"No JSON files found at {input_path}")
        return 0

    state_lookup = load_state_lookup()
    total_records = 0
    total_changes = 0
    all_unresolved = set()

    for path in files:
        records = load_records(path)
        file_changes = 0
        file_unresolved = set()

        for record in records:
            total_records += 1
            changes, unresolved = normalize_record(record, state_lookup)
            file_changes += changes
            file_unresolved.update(unresolved)

        total_changes += file_changes
        all_unresolved.update(file_unresolved)

        if args.in_place:
            write_records(path, records)
            action = "updated"
        elif args.output_dir:
            out_path = args.output_dir.resolve() / path.name
            write_records(out_path, records)
            action = f"wrote {out_path}"
        else:
            action = "dry-run"

        print(f"{path.name}: {file_changes} changes ({action})")
        if file_unresolved:
            print("  unresolved:", ", ".join(sorted(file_unresolved)))

    print("-" * 50)
    print(f"Files processed : {len(files)}")
    print(f"Records checked : {total_records}")
    print(f"State changes   : {total_changes}")
    if all_unresolved:
        print("Unresolved      :", ", ".join(sorted(all_unresolved)))

    if not args.in_place and not args.output_dir:
        print("\nDry run only. Re-run with --in-place to update files.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
