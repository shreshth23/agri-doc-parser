import gc
import json
import os
import sys
from pathlib import Path

# Hide GPU from PyTorch before any imports — prevents CUDA init warning on
# servers where the GPU driver is too old for the installed PyTorch build.
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))

from scripts.extract import extract, get_converter
from scripts.chunk import split_into_varieties
from scripts.llm import extract_variety_json, ensure_model, CLEANUP_STATS, reset_cleanup_stats
from extract_year import extract_year_from_source_pdf


DATA_DIR = Path("data")
OUTPUT_DIR = Path("output")
JSON_DIR = Path("json")

# (pdf filename, clean stem used for output dir and json filename)
PDFS = [
    ("pvjdec2024sign.pdf",         "2024_dec"),
    ("finalpvjjan2025sign.pdf",    "2025_jan"),
    ("pvjfebsign2025.pdf",         "2025_feb"),
    ("pvjmarch2025sign.pdf",       "2025_mar"),
    ("pvjapril2025sign.pdf",       "2025_apr"),
    ("pvjmay2025sign.pdf",         "2025_may"),
    ("pvjjune2025sign.pdf",        "2025_jun"),
    ("pvjaug2025sign.pdf",         "2025_july"),
    ("pvjsept2025sign.pdf",        "2025_aug"),
    ("pvjoct2025sign.pdf",         "2025_sept"),
    ("pvjoct2025sign_0.pdf",       "2025_oct"),
    # ("finalpvjnov2025signed.pdf",  "2025_nov"),   # json/2025_nov.json already extracted
    # ("pvjdec2025sign.pdf",         "2025_dec"),   # json/2025_dec.json already extracted
    ("pvjjan2026-1sign.pdf",       "2026_jan"),
    ("finalpvjfeb2026singed.pdf",  "2026_feb"),
    ("pvjmarch2026sign.pdf",       "2026_mar"),
    # ("pvjapril2026sign.pdf",       "2026_apr"),   # json/2026_apr.json already extracted
    # ("pvjmay2026sign.pdf",         "2026_may"),   # json/2026_may.json already extracted
]


def run(pdf_path: Path, stem: str):
    print(f"\n--- {stem} ({pdf_path.name}) ---")
    reset_cleanup_stats()

    pdf_out_dir = OUTPUT_DIR / stem
    pdf_out_dir.mkdir(parents=True, exist_ok=True)

    # step 1: extract markdown
    md_file = pdf_out_dir / f"{stem}.md"
    if md_file.exists():
        print(f"  skipping extraction, {md_file.name} already exists")
        markdown = md_file.read_text(encoding="utf-8")
    else:
        converter = get_converter()
        markdown = extract(pdf_path, pdf_out_dir, converter, stem=stem).read_text(encoding="utf-8")
        del converter
        gc.collect()

    # step 2: split into per-variety chunks
    varieties = split_into_varieties(markdown)
    print(f"  found {len(varieties)} variety chunks")

    # step 3: extract JSON from each chunk via Ollama
    results = []
    for i, variety in enumerate(varieties):
        print(f"  [{i+1}/{len(varieties)}] {variety['name']} ...", end=" ", flush=True)
        data = extract_variety_json(variety["text"])
        data["source_pdf"] = f"{stem}.pdf"
        data["year"] = extract_year_from_source_pdf(data["source_pdf"])
        results.append(data)
        print("done")

    # step 4: save to json/
    out_file = JSON_DIR / f"{stem}.json"
    out_file.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  saved {len(results)} records -> {out_file}")

    # report how often post-processing had to override the LLM's raw output —
    # this should stay near-zero relative to len(results); a rising rate means
    # the PASS5 prompt needs fixing, not more post-processing rules.
    fired = {k: v for k, v in CLEANUP_STATS.items() if v > 0}
    if fired:
        print(f"  cleanup interventions (of {len(results)} records): {fired}")


if __name__ == "__main__":
    OUTPUT_DIR.mkdir(exist_ok=True)
    JSON_DIR.mkdir(exist_ok=True)

    ensure_model()

    for filename, stem in PDFS:
        pdf_path = DATA_DIR / filename
        if not pdf_path.exists():
            print(f"not found: {pdf_path}")
            continue
        run(pdf_path, stem)
