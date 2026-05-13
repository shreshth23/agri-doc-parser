import re


# each variety block starts with this phrase (English section of the PDF)
PASSPORT_MARKER = "Passport data of the variety"


def split_into_varieties(markdown: str) -> list[dict]:
    # split on the passport marker, case-insensitive
    parts = re.split(rf"(?i){re.escape(PASSPORT_MARKER)}", markdown)

    varieties = []
    for part in parts[1:]:  # first part is everything before the first variety
        # first non-empty line after the marker is usually the variety name
        lines = [l.strip() for l in part.strip().splitlines() if l.strip()]
        name = lines[0].lstrip(":").strip() if lines else "unknown"
        varieties.append({
            "name": name,
            "text": PASSPORT_MARKER + part
        })

    return varieties
