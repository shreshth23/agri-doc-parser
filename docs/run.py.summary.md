# `run.py` — Pipeline Summary

Automated batch runner that watches `todo/` for PDFs, runs the full extraction
pipeline on unprocessed ones, pushes results to MongoDB, then archives the PDFs.

## Entry point: `main()`

1. Ensures `output/` and `json/` directories exist.
2. Calls `find_pending_pdfs()` — globs `todo/*.pdf`, and for each PDF checks whether
   `output/<stem>/<stem>.md` and `json/<stem>.json` already exist (to allow resuming/skipping).
3. If no PDFs found, exits.
4. Otherwise, prints status table, then **for each pending PDF**:
   - If both markdown and JSON already exist → mark succeeded, call `move_pdf()`, skip extraction.
   - Else → call `run_extraction(pdf, stem)`:
     - On success → mark succeeded, call `move_pdf()`.
     - On failure → mark failed, leave PDF in `todo/`.
5. If any PDFs succeeded, call `push_to_mongo(succeeded)` once for the whole batch.
6. Print final summary (succeeded/failed counts).

## Per-PDF pipeline: `run_extraction(pdf_path, stem)`

Imports lazily from `scripts.extract`, `scripts.chunk`, `scripts.llm`.

**Step 1 — Markdown extraction (docling)**
- If `output/<stem>/<stem>.md` already exists → load it, skip extraction.
- Else:
  - `get_converter()` builds a docling converter.
  - `extract(pdf_path, pdf_out_dir, converter, stem=stem)` runs OCR/parsing and writes the `.md` file.
  - Converter is deleted and `gc.collect()` called to free memory.
  - Fails (returns `False`) if extraction throws or produces empty markdown.

**Step 2 — Chunking + LLM extraction to JSON**
- If `json/<stem>.json` already exists → skip (return `True`).
- `split_into_varieties(markdown)` splits the markdown into per-variety text chunks.
- If no chunks found → write empty `[]` JSON and return `True`.
- `ensure_model()` loads/starts the LLM.
- For each variety chunk: `extract_variety_json(variety["text"])` calls the LLM to extract
  structured fields, tags result with `source_pdf`, appends to `results` (errors per-chunk are
  caught and logged, not fatal).
- Writes all results to `json/<stem>.json`.
- Reports any `CLEANUP_STATS` interventions that fired during LLM post-processing.

## Batch step: `push_to_mongo(stems_done)`

Runs once after all PDFs in the batch are processed.

1. Connects to MongoDB (`MONGO_URI` env var, default `mongodb://localhost:27017`), db `agri_db`,
   collection `varieties`. If connection fails, skips (JSON stays safely on disk).
2. For each succeeded stem, loads `json/<stem>.json` and inserts each record:
   - `_id` is an md5 hash of `denomination|crop_name|filing_date` (dedup key).
   - `DuplicateKeyError` → counted as skipped (already in DB).
   - Other errors counted separately.
3. Calls `run_normalize(col)` (from `normalize_states_mongo`) — normalizes state names across the collection.
4. Calls `run_normalize_variety_type(col)` (from `normalize_variety_type_mongo`) — normalizes `variety_type`/classification fields.
5. Closes the Mongo client.

## Final step: `move_pdf(pdf_path)`

Moves the successfully processed PDF from `todo/` → `data/` (or deletes it from `todo/` if a
same-named file already exists in `data/`).

## Explicitly skipped steps (not run by `run.py`)
- `add_applicant_village_points` (geotagging)
- `sync_to_atlas`

## Overall sequence per run

```
find_pending_pdfs()
  └─ for each PDF:
       ├─ [if not done] run_extraction()
       │     ├─ get_converter() + extract()        (docling → markdown)
       │     ├─ split_into_varieties()              (chunk markdown)
       │     ├─ ensure_model()
       │     └─ extract_variety_json() × N chunks   (LLM → JSON records)
       └─ move_pdf()                                (todo/ → data/)
  └─ push_to_mongo(all succeeded stems)
       ├─ insert records (dedup via md5 _id)
       ├─ run_normalize()             (state names)
       └─ run_normalize_variety_type()
```
