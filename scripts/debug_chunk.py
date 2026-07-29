import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from scripts.chunk import split_into_varieties

MD_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "output", "2025_dec", "2025_dec.md")
SEARCH = sys.argv[1] if len(sys.argv) > 1 else ""

with open(MD_FILE, encoding="utf-8") as f:
    markdown = f.read()

varieties = split_into_varieties(markdown)

if not SEARCH:
    print("Available chunks:")
    for v in varieties:
        print(f"  - {v['name']}")
    sys.exit(0)

for v in varieties:
    if SEARCH.lower() in v["name"].lower() or SEARCH.lower() in v["text"].lower():
        print(f"=== CHUNK: {v['name']} ===")
        print(v["text"])
        print(f"\n=== END (total {len(v['text'])} chars) ===")
        break
else:
    print(f"No chunk found matching '{SEARCH}'")
    print("Available chunks:")
    for v in varieties:
        print(f"  - {v['name']}")
