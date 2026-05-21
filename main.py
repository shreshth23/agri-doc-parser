import gc
import json
import subprocess
import time
from pathlib import Path

from scripts.extract import extract, get_converter
from scripts.chunk import split_into_varieties
from scripts.llm import extract_variety_json, ensure_model


def stop_ollama():
    subprocess.run(["taskkill", "/F", "/IM", "ollama.exe"], capture_output=True)
    time.sleep(2)
    print("  ollama stopped")


def start_ollama():
    subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)  # give it time to start
    print("  ollama started")

DATA_DIR = Path("data")
OUTPUT_DIR = Path("output")
JSON_DIR = Path("json")

pdfs = [
    DATA_DIR / "2025_dec.pdf",
    DATA_DIR / "2026_jan.pdf",
]


def run(pdf_path: Path):
    print(f"\n--- {pdf_path.name} ---")

    pdf_out_dir = OUTPUT_DIR / pdf_path.stem
    pdf_out_dir.mkdir(parents=True, exist_ok=True)

    # step 1: extract markdown (stop ollama to free RAM for docling)
    md_file = pdf_out_dir / f"{pdf_path.stem}.md"
    if md_file.exists():
        print(f"  skipping extraction, {md_file.name} already exists")
        markdown = md_file.read_text(encoding="utf-8")
    else:
        stop_ollama()
        converter = get_converter()
        markdown = extract(pdf_path, pdf_out_dir, converter).read_text(encoding="utf-8")
        del converter
        gc.collect()
        start_ollama()

    # step 2: split into per-variety chunks
    varieties = split_into_varieties(markdown)
    print(f"  found {len(varieties)} variety chunks")

    # step 3: extract JSON from each chunk via Ollama
    results = []
    for i, variety in enumerate(varieties):
        print(f"  [{i+1}/{len(varieties)}] {variety['name']} ...", end=" ", flush=True)
        data = extract_variety_json(variety["text"])
        data["source_pdf"] = pdf_path.name
        results.append(data)
        print("done")

    # step 4: save to json/
    out_file = JSON_DIR / f"{pdf_path.stem}.json"
    out_file.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  saved {len(results)} records -> {out_file}")


if __name__ == "__main__":
    OUTPUT_DIR.mkdir(exist_ok=True)
    JSON_DIR.mkdir(exist_ok=True)

    ensure_model()

    for pdf in pdfs:
        if not pdf.exists():
            print(f"not found: {pdf}")
            continue
        run(pdf)
