"""
Automated pipeline runner.

Watches the `todo/` folder for PDFs, runs the full extraction pipeline on any
that haven't been processed yet, pushes results to MongoDB, and moves each PDF
to `data/` on success.

Steps per PDF:
  1. Extract markdown via docling  (skipped if output/<stem>/<stem>.md exists)
  2. Chunk + LLM-extract JSON      (skipped if json/<stem>.json exists)
  3. Push all JSON to MongoDB + normalize state names + geotag applicants
     (deduplication built-in; geotagging re-scans all human applicants each
     run — see tools/add_applicant_village_points.py::run_geotagging — so
     agri_db.locations never drifts out of sync with agri_db.varieties)
  4. Move PDF: todo/ → data/

Step 3 is what fills agri_db.locations, which the portal's map tab
(web_service/browseData, GET /api/locations) and the analysis page read.

Usage:
    python run.py                          # process todo/ PDFs → local MongoDB
    python run.py --target atlas           # same, but write straight to Atlas
    python run.py --db-only                # no PDFs: re-push every json/*.json,
                                           # normalize, and rebuild locations
    python run.py --db-only --target atlas # refresh the deployed portal's data

--target atlas reads ATLAS_URI from .env (never hard-code it). The default
target is $MONGO_URI, else mongodb://localhost:27017.

The stem for output dirs / JSON files is the PDF filename without extension.
Example: "pvjjune2026sign.pdf" → stem "pvjjune2026sign",
         output/pvjjune2026sign/pvjjune2026sign.md, json/pvjjune2026sign.json
"""

import gc
import json
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT       = Path(__file__).resolve().parent
TODO_DIR   = ROOT / "todo"
DATA_DIR   = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
JSON_DIR   = ROOT / "json"
TOOLS_DIR  = ROOT / "tools"

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TOOLS_DIR))


def find_pending_pdfs() -> list[tuple[Path, str]]:
    """Return list of (pdf_path, stem) for PDFs in todo/ that need processing."""
    TODO_DIR.mkdir(exist_ok=True)
    pdfs = sorted(TODO_DIR.glob("*.pdf"))
    if not pdfs:
        return []

    pending = []
    for pdf in pdfs:
        stem    = pdf.stem
        md_done = (OUTPUT_DIR / stem / f"{stem}.md").exists()
        js_done = (JSON_DIR / f"{stem}.json").exists()
        pending.append((pdf, stem, md_done, js_done))
    return pending


def run_extraction(pdf_path: Path, stem: str) -> bool:
    """Steps 1 + 2: extract markdown, then LLM-extract JSON. Returns True on success."""
    from scripts.extract import extract, get_converter
    from scripts.chunk import split_into_varieties
    from scripts.llm import extract_variety_json, ensure_model, CLEANUP_STATS, reset_cleanup_stats
    from extract_year import extract_year_from_source_pdf

    print(f"\n{'='*60}")
    print(f"  Processing: {pdf_path.name}  (stem: {stem})")
    print(f"{'='*60}")
    reset_cleanup_stats()

    pdf_out_dir = OUTPUT_DIR / stem
    pdf_out_dir.mkdir(parents=True, exist_ok=True)

    # ── Step 1: extract markdown ──────────────────────────────────────────────
    md_file = pdf_out_dir / f"{stem}.md"
    if md_file.exists():
        print(f"  [skip] markdown already exists: {md_file}")
        markdown = md_file.read_text(encoding="utf-8")
    else:
        print(f"  [extract] running docling on {pdf_path.name} ...")
        try:
            converter = get_converter()
            markdown  = extract(pdf_path, pdf_out_dir, converter, stem=stem).read_text(encoding="utf-8")
            del converter
            gc.collect()
        except Exception as exc:
            print(f"  [ERROR] extraction failed: {exc}")
            return False

        if not markdown.strip():
            print(f"  [ERROR] extraction produced empty markdown — skipping")
            return False

    # ── Step 2: LLM extraction → JSON ────────────────────────────────────────
    json_file = JSON_DIR / f"{stem}.json"
    if json_file.exists():
        print(f"  [skip] JSON already exists: {json_file}")
        return True

    varieties = split_into_varieties(markdown)
    print(f"  [chunk] {len(varieties)} variety chunks found")

    if not varieties:
        print(f"  [WARN] no variety chunks found in markdown — saving empty JSON")
        json_file.write_text("[]", encoding="utf-8")
        return True

    ensure_model()

    results = []
    for i, variety in enumerate(varieties):
        print(f"  [{i+1}/{len(varieties)}] {variety['name']} ...", end=" ", flush=True)
        try:
            data = extract_variety_json(variety["text"])
            data["source_pdf"] = f"{stem}.pdf"
            data["year"] = extract_year_from_source_pdf(data["source_pdf"])
            results.append(data)
            print("done")
        except Exception as exc:
            print(f"ERROR: {exc}")

    JSON_DIR.mkdir(exist_ok=True)
    json_file.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  [json] saved {len(results)} records → {json_file}")

    fired = {k: v for k, v in CLEANUP_STATS.items() if v > 0}
    if fired:
        print(f"  [cleanup] interventions (of {len(results)} records): {fired}")

    return True


def resolve_mongo_uri(target: str) -> str:
    """Connection string for --target local|atlas (see tools/db_config.py)."""
    from tools import db_config
    if target == "atlas":
        uri = db_config.atlas_uri()   # also tunnels via MONGO_PROXY on the lab PC
        if not uri:
            sys.exit("ATLAS_URI is not set. Add it to .env (see .env.example).")
        return uri
    return os.environ.get("MONGO_URI", db_config.LOCAL_URI)


def push_to_mongo(stems_done: list[str], target: str = "local"):
    """Step 3: push JSON for the given stems, normalize, and rebuild agri_db.locations."""
    from pymongo import MongoClient
    from pymongo.errors import ConnectionFailure, DuplicateKeyError
    from normalize_states_mongo       import run_normalize
    from normalize_variety_type_mongo import run_normalize_variety_type
    from extract_year_mongo           import run_extract_year
    import hashlib

    MONGO_URI  = resolve_mongo_uri(target)
    DB_NAME    = "agri_db"
    COLLECTION = "varieties"

    from tools import db_config
    print(f"\n{'='*60}")
    print(f"  Pushing to MongoDB: {db_config.safe(MONGO_URI)}")
    print(f"{'='*60}")

    try:
        client = MongoClient(MONGO_URI, **db_config.client_kwargs(MONGO_URI))
        client.admin.command("ping")
    except ConnectionFailure as exc:
        print(f"  [ERROR] Cannot connect to MongoDB: {exc}")
        print(f"  Skipping MongoDB push — JSON files are saved and safe.")
        return

    col = client[DB_NAME][COLLECTION]

    def make_id(record: dict) -> str:
        key = "|".join([
            record.get("denomination") or "",
            record.get("crop_name")    or "",
            record.get("filing_date")  or "",
        ])
        return hashlib.md5(key.encode()).hexdigest()

    total = inserted = skipped = errors = 0

    for stem in stems_done:
        jf = JSON_DIR / f"{stem}.json"
        if not jf.exists():
            print(f"  [WARN] {jf} not found — skipping")
            continue
        records = json.loads(jf.read_text(encoding="utf-8"))
        print(f"\n  --- {jf.name}  ({len(records)} records) ---")
        for record in records:
            total += 1
            record["_id"] = make_id(record)
            try:
                col.insert_one(record)
                inserted += 1
                print(f"    [+] {record.get('denomination')} | {record.get('crop_name')}")
            except DuplicateKeyError:
                skipped += 1
            except Exception as exc:
                errors += 1
                print(f"    [ERROR] {record.get('denomination')}: {exc}")

    print(f"\n  Total: {total}  Inserted: {inserted}  Skipped (dupes): {skipped}  Errors: {errors}")
    print(f"  DB total now: {col.count_documents({})}")

    print("\n  --- Normalizing state names ---")
    stats = run_normalize(col)
    print(f"  Checked: {stats['total']}  Changed: {stats['changed']}  Unresolved: {stats['unresolved_docs']}")

    print("\n  --- Normalizing variety_type and classification ---")
    stats2 = run_normalize_variety_type(col)
    print(f"  Checked: {stats2['total']}  Changed: {stats2['changed']}")

    print("\n  --- Backfilling year from source_pdf ---")
    stats3 = run_extract_year(col)
    print(f"  Checked: {stats3['total']}  Changed: {stats3['changed']}  Unresolved: {stats3['unresolved']}")

    print("\n  --- Geotagging applicants (agri_db.locations) ---")
    from tools.add_applicant_village_points import run_geotagging
    loc_col = client[DB_NAME]["locations"]
    geo_stats = run_geotagging(col, loc_col)
    print(f"  village={geo_stats['village']}  tehsil={geo_stats['tehsil']}  "
          f"district={geo_stats['district']}  state={geo_stats['state']}  "
          f"unresolved={geo_stats['unresolved']}")

    client.close()


def move_pdf(pdf_path: Path):
    """Move a processed PDF from todo/ to data/."""
    DATA_DIR.mkdir(exist_ok=True)
    dest = DATA_DIR / pdf_path.name
    if dest.exists():
        print(f"  [move] {pdf_path.name} already in data/ — removing from todo/")
        pdf_path.unlink()
    else:
        shutil.move(str(pdf_path), str(dest))
        print(f"  [move] {pdf_path.name} → data/")


def main():
    import argparse
    ap = argparse.ArgumentParser(description="PDF -> JSON -> MongoDB pipeline")
    ap.add_argument("--target", choices=["local", "atlas"], default="local",
                    help="MongoDB to write to (atlas uses ATLAS_URI from .env)")
    ap.add_argument("--db-only", action="store_true",
                    help="skip PDFs; push every json/*.json and rebuild locations")
    args = ap.parse_args()

    OUTPUT_DIR.mkdir(exist_ok=True)
    JSON_DIR.mkdir(exist_ok=True)

    if args.db_only:
        stems = sorted(p.stem for p in JSON_DIR.glob("*.json"))
        if not stems:
            print(f"No JSON files in {JSON_DIR} — nothing to push.")
            return
        print(f"--db-only: pushing {len(stems)} JSON file(s) from {JSON_DIR}")
        push_to_mongo(stems, args.target)
        return

    pending = find_pending_pdfs()

    if not pending:
        print(f"No PDFs found in {TODO_DIR} — nothing to do.")
        return

    print(f"Found {len(pending)} PDF(s) in {TODO_DIR}:")
    for pdf, stem, md_done, js_done in pending:
        md_status = "md:done" if md_done else "md:pending"
        js_status = "json:done" if js_done else "json:pending"
        print(f"  {pdf.name}  [{md_status}  {js_status}]")

    succeeded = []
    failed    = []

    for pdf, stem, md_done, js_done in pending:
        if md_done and js_done:
            print(f"\n  [skip] {pdf.name} — both md and json already exist")
            succeeded.append(stem)
            move_pdf(pdf)
            continue

        ok = run_extraction(pdf, stem)
        if ok:
            succeeded.append(stem)
            move_pdf(pdf)
        else:
            failed.append(pdf.name)
            print(f"  [FAIL] {pdf.name} — keeping in todo/, not moving to data/")

    if succeeded:
        push_to_mongo(succeeded, args.target)

    print(f"\n{'='*60}")
    print(f"  Done.  Succeeded: {len(succeeded)}  Failed: {len(failed)}")
    if failed:
        print(f"  Failed PDFs (still in todo/): {', '.join(failed)}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
