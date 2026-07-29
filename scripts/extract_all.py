"""Extract markdown from all PDFs in data/ — skips if already extracted."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from pathlib import Path
from scripts.extract import extract, get_converter

DATA_DIR = Path("data")
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

pdfs = list(DATA_DIR.glob("*.pdf"))
if not pdfs:
    print("No PDFs found in data/")
    sys.exit(0)

print(f"Found {len(pdfs)} PDFs: {[p.name for p in pdfs]}\n")

converter = None
for pdf in sorted(pdfs):
    out_dir = OUTPUT_DIR / pdf.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    md_file = out_dir / f"{pdf.stem}.md"

    if md_file.exists():
        print(f"[skip] {pdf.name} -> {md_file} already exists")
        continue

    print(f"[extract] {pdf.name}")
    if converter is None:
        converter = get_converter()
    extract(pdf, out_dir, converter)
    print()

print("\nDone. Markdown files:")
for pdf in sorted(pdfs):
    md = OUTPUT_DIR / pdf.stem / f"{pdf.stem}.md"
    size = f"{md.stat().st_size // 1024}KB" if md.exists() else "MISSING"
    print(f"  {md}  ({size})")
