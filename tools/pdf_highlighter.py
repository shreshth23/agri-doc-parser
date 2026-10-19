"""
Highlight the evidence sentences cited by research_papers/trait_climate_findings.html
directly inside the source PDFs.

The memo's citations are paraphrases, not verbatim quotes, so this fuzzy-matches
each claim against the cited page's own text to find the real supporting sentence,
then adds a highlight annotation over it. Originals are overwritten in place after
a timestamped backup is written to the scratchpad.

Usage:
    C:/Users/shres/miniconda3/envs/agri/python.exe tools/pdf_highlighter.py
"""

from __future__ import annotations

import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

import pymupdf
from bs4 import BeautifulSoup
from rapidfuzz import fuzz

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RESEARCH_DIR = Path(r"D:\IITD\THESIS\agri-doc-parser\research_papers")
HTML_PATH = RESEARCH_DIR / "trait_climate_findings.html"
SCRATCHPAD = Path(
    r"C:\Users\shres\AppData\Local\Temp\claude\D--IITD-THESIS\3e9c074b-de5c-4b87-95e1-2339fcc540c1\scratchpad"
)
REPORT_PATH = SCRATCHPAD / "pdf_highlight_report.md"

HIGHLIGHT_COLOR = (1, 0.92, 0.23)
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
HREF_RE = re.compile(r"^(?P<file>.+\.pdf)#page=(?P<page>\d+)$")

SCORE_SKIP = 45
SCORE_LOW_CONF = 65


@dataclass
class Citation:
    pdf: str
    page: int
    claims: list[str] = field(default_factory=list)


@dataclass
class MatchResult:
    citation: Citation
    claim: str
    matched_text: str
    score: float
    method: str
    highlighted: bool


def backup_pdfs() -> Path:
    dest = SCRATCHPAD / f"pdf_backup_{datetime.now():%Y%m%d_%H%M%S}"
    dest.mkdir(parents=True, exist_ok=True)
    for pdf in RESEARCH_DIR.glob("*.pdf"):
        shutil.copy2(pdf, dest / pdf.name)
    return dest


def _claim_text(li, link, multi: bool) -> str:
    if not multi:
        return li.get_text(" ", strip=True)
    lead = []
    for node in li.children:
        if node is link:
            break
        text = node.get_text(" ", strip=True) if hasattr(node, "get_text") else str(node).strip()
        if text:
            lead.append(text)
    return f"{' '.join(lead)} {link.get_text(strip=True)}".strip()


def extract_citation_manifest(html_path: Path) -> dict[tuple[str, int], Citation]:
    soup = BeautifulSoup(html_path.read_text(encoding="utf-8"), "lxml")
    manifest: dict[tuple[str, int], Citation] = {}
    for li in soup.select("li"):
        links = li.select("a.pagelink")
        if not links:
            continue
        multi = len(links) > 1
        for a in links:
            m = HREF_RE.match(unquote(a.get("href", "")))
            if not m:
                continue
            key = (m["file"], int(m["page"]))
            citation = manifest.setdefault(key, Citation(m["file"], int(m["page"])))
            citation.claims.append(_claim_text(li, a, multi))
    return manifest


def page_candidates(page: "pymupdf.Page") -> tuple[list[str], list[str]]:
    blocks = [b for b in page.get_text("blocks") if b[6] == 0]
    mid_x = page.rect.width / 2
    left = sorted([b for b in blocks if b[0] < mid_x], key=lambda b: b[1])
    right = sorted([b for b in blocks if b[0] >= mid_x], key=lambda b: b[1])
    ordered = left + right if (len(left) > 1 and len(right) > 1) else sorted(blocks, key=lambda b: b[1])

    raw = unicodedata.normalize("NFKC", "\n".join(b[4] for b in ordered))
    raw = re.sub(r"-\n\s*", "", raw)
    lines = [l.strip() for l in raw.split("\n") if l.strip()]
    joined = re.sub(r"\s{2,}", " ", re.sub(r"\s*\n\s*", " ", raw)).strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(])", joined) if len(s.strip()) > 15]
    return sentences, lines


def score_candidate(claim: str, candidate: str) -> float:
    base = fuzz.token_set_ratio(claim, candidate)
    claim_nums = set(NUM_RE.findall(claim))
    if claim_nums:
        overlap = len(claim_nums & set(NUM_RE.findall(candidate))) / len(claim_nums)
        base += 15 * overlap - 5 * (1 - overlap)
    return max(0.0, min(100.0, base))


def best_match(claim: str, sentences: list[str], lines: list[str]) -> tuple[str, float]:
    pool = sentences + lines
    if not pool:
        return "", 0.0
    return max(((c, score_candidate(claim, c)) for c in pool), key=lambda t: t[1])


def _shrink_candidates(text: str):
    yield text, "full-sentence"
    clauses = re.split(r"[,;:]\s+", text)
    if len(clauses) > 1:
        yield max(clauses, key=len), "longest-clause"
    words = text.split()
    if len(words) > 8:
        mid = len(words) // 2
        yield " ".join(words[:mid]), "first-half"
        yield " ".join(words[mid:]), "second-half"
    nums = NUM_RE.findall(text)
    if nums:
        i = text.find(nums[0])
        yield text[max(0, i - 25): i + 25], "number-anchor-window"


def highlight_block_fallback(page: "pymupdf.Page", candidate_line: str) -> bool:
    needle = candidate_line[:20]
    for b in page.get_text("blocks"):
        if needle and needle in b[4]:
            annot = page.add_highlight_annot(pymupdf.Rect(b[:4]))
            annot.set_colors(stroke=HIGHLIGHT_COLOR)
            annot.update()
            return True
    return False


def highlight_sentence(page: "pymupdf.Page", text: str) -> tuple[bool, str]:
    for candidate, method in _shrink_candidates(text):
        quads = page.search_for(candidate, quads=True)
        if quads:
            annot = page.add_highlight_annot(quads)
            annot.set_colors(stroke=HIGHLIGHT_COLOR)
            annot.update()
            return True, method
    if highlight_block_fallback(page, text):
        return True, "block-fallback"
    return False, "not-found"


def process_pdf(pdf_path: Path, citations: list[Citation]) -> list[MatchResult]:
    results: list[MatchResult] = []
    tmp = pdf_path.with_suffix(".pdf.tmp")
    doc = pymupdf.open(pdf_path)
    try:
        for citation in citations:
            if not (1 <= citation.page <= doc.page_count):
                for claim in citation.claims:
                    results.append(MatchResult(citation, claim, "", 0.0, "page-out-of-range", False))
                continue
            page = doc[citation.page - 1]
            sentences, lines = page_candidates(page)
            for claim in citation.claims:
                matched_text, score = best_match(claim, sentences, lines)
                if score < SCORE_SKIP or not matched_text:
                    results.append(MatchResult(citation, claim, matched_text, score, "skipped-low-score", False))
                    continue
                ok, method = highlight_sentence(page, matched_text)
                results.append(MatchResult(citation, claim, matched_text, score, method, ok))
        doc.save(tmp, garbage=4, deflate=True)
    finally:
        doc.close()
    if tmp.exists():
        tmp.replace(pdf_path)
    return results


def write_report(all_results: list[MatchResult]) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    by_pdf: dict[str, list[MatchResult]] = {}
    for r in all_results:
        by_pdf.setdefault(r.citation.pdf, []).append(r)

    with REPORT_PATH.open("w", encoding="utf-8") as f:
        f.write(f"# PDF highlight report — {datetime.now():%Y-%m-%d %H:%M}\n")
        for pdf in sorted(by_pdf):
            f.write(f"\n## {pdf}\n\n")
            for r in sorted(by_pdf[pdf], key=lambda r: r.citation.page):
                tag = "OK" if r.highlighted else "SKIPPED"
                conf = " LOW-CONF" if r.highlighted and r.score < SCORE_LOW_CONF else ""
                f.write(f"- p.{r.citation.page} [{tag}{conf} score={r.score:.0f} via={r.method}]\n")
                f.write(f"  - claim:   {r.claim}\n")
                f.write(f"  - matched: {r.matched_text}\n")


def main() -> None:
    manifest = extract_citation_manifest(HTML_PATH)
    by_pdf: dict[str, list[Citation]] = {}
    for citation in manifest.values():
        by_pdf.setdefault(citation.pdf, []).append(citation)

    missing = [pdf for pdf in by_pdf if not (RESEARCH_DIR / pdf).exists()]
    if missing:
        print(f"ERROR: {len(missing)} cited PDF(s) not found on disk: {missing}")
        sys.exit(1)

    backup_dir = backup_pdfs()
    print(f"Backed up {len(list(RESEARCH_DIR.glob('*.pdf')))} PDFs to {backup_dir}")

    all_results: list[MatchResult] = []
    for pdf_name, citations in by_pdf.items():
        all_results.extend(process_pdf(RESEARCH_DIR / pdf_name, citations))

    write_report(all_results)

    n_ok = sum(1 for r in all_results if r.highlighted)
    n_low = sum(1 for r in all_results if r.highlighted and r.score < SCORE_LOW_CONF)
    n_total = len(all_results)
    print(f"{n_ok}/{n_total} claims highlighted ({n_low} low-confidence). Report: {REPORT_PATH}")


if __name__ == "__main__":
    main()
