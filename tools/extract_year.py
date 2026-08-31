"""
Extract the PVJ issue year and backfill it as a `year` field in JSON records.

The year isn't printed anywhere reliable inside the passport text itself, but
every `source_pdf` value embeds it (clean stems like "2025_dec.pdf", or raw
PVJ filenames like "pvjjune2026sign.pdf"). `extract_year_from_source_pdf()` is
the single regex used both here and by the live pipeline (run.py / main.py)
so backfilled and freshly-extracted records stay consistent.

By default this is a dry run. Use --in-place to update files, or --output-dir
to write updated copies elsewhere. Records that already have a non-null
`year` are left untouched unless --force is passed.

Usage:
    python tools/extract_year.py
    python tools/extract_year.py --in-place
    python tools/extract_year.py --input json/2025_dec.json --output-dir json_with_year
    python tools/extract_year.py --in-place --force
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
JSON_DIR = ROOT / "json"

_YEAR_RE = re.compile(r"((?:19|20)\d{2})")


def extract_year_from_source_pdf(source_pdf: Any) -> int | None:
    """Pull a 4-digit year out of a source_pdf filename via regex. None if absent/unparseable."""
    if not isinstance(source_pdf, str):
        return None
    match = _YEAR_RE.search(source_pdf)
    return int(match.group(1)) if match else None


def add_year(record: dict, force: bool = False) -> bool:
    """Set record["year"] from source_pdf if missing (or always, if force). Returns True if changed."""
    if not force and record.get("year") is not None:
        return False

    year = extract_year_from_source_pdf(record.get("source_pdf"))
    if record.get("year") == year:
        return False
    record["year"] = year
    return True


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
        description="Backfill the `year` field in extracted PVJ JSON records from source_pdf.",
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
        help="Overwrite the input JSON files with the year field added.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Write updated files to this directory instead of overwriting.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-derive year even for records that already have one.",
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

    total_records = 0
    total_changes = 0
    unresolved = []

    for path in files:
        records = load_records(path)
        file_changes = 0

        for record in records:
            total_records += 1
            if add_year(record, force=args.force):
                file_changes += 1
            if record.get("year") is None:
                unresolved.append(f"{path.name}: {record.get('source_pdf')!r}")

        total_changes += file_changes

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

    print("-" * 50)
    print(f"Files processed : {len(files)}")
    print(f"Records checked : {total_records}")
    print(f"Year changes    : {total_changes}")
    if unresolved:
        print(f"Unresolved      : {len(unresolved)}")
        for line in unresolved:
            print(f"  {line}")

    if not args.in_place and not args.output_dir:
        print("\nDry run only. Re-run with --in-place to update files.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
