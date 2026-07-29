import re

PASSPORT_MARKER = "Passport data of the variety"

# Matches English intro paragraphs across all observed format variants:
#   "1.  Application  No."      — inline number (most common)
#   "## 9.\n\nApplication No."  — number as markdown heading
#   "- 7.\n\nApplication No."   — number as markdown list item
#   "2 . Application No."       — space between number and dot
#   "17. Application No filed"  — missing period after No
# Safe: Hindi uses Devanagari "आवेदन संख्या" — never "Application No" in English
_INTRO_RE = re.compile(
    r'\n{2,}(?:(?:##|-)\s+)?\d+\s*\.\s*Application[ \t]+No\.?',
    re.IGNORECASE
)


def split_into_varieties(markdown: str) -> list[dict]:
    matches = list(_INTRO_RE.finditer(markdown))

    varieties = []
    for i, match in enumerate(matches):
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        chunk = markdown[start:end].strip()

        # Try 1: denomination on line immediately after the passport marker (Dec 2025 style)
        pm = re.search(
            rf'(?i){re.escape(PASSPORT_MARKER)}[^\n]*\n[\s:]*([^\n]+)',
            chunk
        )
        name = pm.group(1).strip().lstrip(':').strip() if pm else ""

        # Try 2: "Denomination : <name>" field anywhere in chunk (Jan 2026 style where
        # denomination appears before the passport marker)
        if not name or name.lower() in ("applicant", "address", "nationality"):
            dm = re.search(r'(?i)Denomination\s*[:\-]\s*([^\n]+)', chunk)
            name = dm.group(1).strip() if dm else f"variety_{i + 1}"

        varieties.append({"name": name, "text": chunk})

    return varieties
