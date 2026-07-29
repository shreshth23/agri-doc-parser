proxy = http://10.10.78.62:3128
# agri-doc-parser

Extracts structured JSON from Plant Variety Journal of India (PVJ) PDFs published by PPVFRA.

**Pipeline:** PDF → docling (markdown) → chunker (per-variety) → Ollama LLM → JSON

## Requirements

- Python 3.11+
- [Ollama](https://ollama.com/download/windows) installed and a model pulled (see below)

## Setup

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> First run downloads docling layout models (~2GB). One-time only.

## Ollama setup

Install Ollama from https://ollama.com/download/windows, then pull a model:

```powershell
ollama pull llama3.2
```

> On low RAM machines (8GB), use `llama3.2:1b` instead.

## Data

Put PDFs inside `data/`. To add more PDFs, append to the `pdfs` list in `main.py`:

```python
pdfs = [
    DATA_DIR / "2025_dec.pdf",
    DATA_DIR / "2026_jan.pdf",  # add here
]
```

## Running the pipeline

```powershell
python main.py
```

This runs all steps in order:
1. **Extract** — docling converts each PDF to markdown (saved under `output/<pdf_name>/`)
2. **Chunk** — splits markdown into one block per variety using passport section boundaries
3. **LLM** — sends each chunk to Ollama, gets structured JSON back
4. **Save** — writes results to `json/<pdf_name>.json`

If a PDF has already been extracted, that step is skipped automatically.

## Output

```
output/
└── 2025_dec/
    ├── 2025_dec.md        # full document markdown
    ├── table_0.csv        # detected tables
    └── table_1.csv
json/
└── 2025_dec.json          # final extracted variety records
```

Both `output/` and `json/` are gitignored.

## Exploration / debugging

```powershell
python scripts/explore.py
```

Runs docling on the PDFs and dumps raw markdown and tables to `output/`. Useful for inspecting extraction quality before running the full pipeline.

## Notes

- The pipeline stops Ollama automatically during PDF extraction to free RAM, then restarts it for the LLM step
- `images_scale=0.5` is set to reduce memory usage on CPU-only machines — increase on servers with more RAM for better layout detection
- Tested on Windows 11, Python 3.11, i3 11th gen CPU, 8GB RAM
