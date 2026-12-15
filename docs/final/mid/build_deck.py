"""
Final MTP deck in the mid-term theme, 11 slides.
Built on a copy of "MTP Mid-Term Presentation.pptx": its title slide and one content slide are cloned
(corner grid, frame lines, IITD watermark, page box), then the original slides are removed.
Diagrams: mid/diagrams.html -> render_diagrams.ps1 -> mid/png/*.png.  Notes: mid/presentation_script.txt.
Run: py docs/final/mid/build_deck.py  ->  docs/final/mid/Final_MTP_Presentation.pptx
"""
import copy
import re
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = Path(__file__).parent
DOCS = HERE.parent.parent
TEMPLATE = DOCS.parent.parent / "MTP Mid-Term Presentation.pptx"
PNG, CROPS = HERE / "png", HERE / "_crops"
CROPS.mkdir(exist_ok=True)

FONT = "Arial"
BLACK = RGBColor(0x00, 0x00, 0x00)
INK = RGBColor(0x2D, 0x2D, 0x2D)
BODY = RGBColor(0x4A, 0x4A, 0x4A)
MUTED = RGBColor(0x80, 0x80, 0x80)
BOXBG = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xCF, 0xCF, 0xCF)

L, R = 2.6, 18.6          # content left / right edge (inches); slide is 20 x 11.25
CW = R - L

prs = Presentation(TEMPLATE)
ORIG = list(prs.slides)
TITLE_SRC, CONTENT_SRC = ORIG[0], ORIG[1]
SKIP_RELS = ("slideLayout", "notesSlide")


def clone(src):
    """Append a copy of src (shapes, background, images) as a new slide."""
    dst = prs.slides.add_slide(src.slide_layout)
    for ph in list(dst.placeholders):
        ph._element.getparent().remove(ph._element)
    rid = {}
    for k, rel in src.part.rels.items():
        if not rel.is_external and not rel.reltype.endswith(SKIP_RELS):
            rid[k] = dst.part.relate_to(rel.target_part, rel.reltype)
    bg = src._element.cSld.find(qn("p:bg"))
    if bg is not None:
        dst._element.cSld.insert(0, copy.deepcopy(bg))
    tree = dst.shapes._spTree
    for el in src.shapes._spTree:
        if el.tag in (qn("p:nvGrpSpPr"), qn("p:grpSpPr")):
            continue
        new = copy.deepcopy(el)
        for e in new.iter():
            for a, v in list(e.attrib.items()):
                if a.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}") and v in rid:
                    e.set(a, rid[v])
        tree.append(new)
    return dst


def find(sl, pattern):
    for sh in sl.shapes:
        if sh.has_text_frame and re.search(pattern, sh.text_frame.text):
            return sh
    raise KeyError(pattern)


def drop(sh):
    sh._element.getparent().remove(sh._element)


def set_text(sh, txt, size=None, color=None, bold=None, font=FONT, width=None):
    """Replace a template text box's text, keeping its position and paragraph style."""
    tf = sh.text_frame
    p0 = tf.paragraphs[0]
    for p in tf.paragraphs[1:]:
        p._p.getparent().remove(p._p)
    for r in p0.runs[1:]:
        r._r.getparent().remove(r._r)
    r = p0.runs[0]
    r.text = txt
    r.font.name = font
    if size: r.font.size = Pt(size)
    if color is not None: r.font.color.rgb = color
    if bold is not None: r.font.bold = bold
    if width: sh.width = Inches(width)
    tf.word_wrap = True


def text(sl, x, y, w, h, t, size, color=BODY, bold=False, italic=False, align=PP_ALIGN.LEFT, font=FONT):
    tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, ln in enumerate(t if isinstance(t, list) else [t]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = ln
        r.font.name, r.font.size, r.font.bold, r.font.italic = font, Pt(size), bold, italic
        r.font.color.rgb = color
    return tb


def bullets(sl, x, y, w, h, items, size=24, after=14):
    """items: (bold lead, rest) or str. Round bullets with a hanging indent, like the mid-term deck."""
    tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, it in enumerate(items):
        lead, rest = it if isinstance(it, tuple) else ("", it)
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(after)
        p.line_spacing = 1.1
        pPr = p._p.get_or_add_pPr()
        pPr.set("marL", str(int(Inches(0.42))))
        pPr.set("indent", str(-int(Inches(0.42))))
        bu = pPr.makeelement(qn("a:buChar"), {"char": "•"})
        pPr.append(bu)
        for t, b in ((lead, True), (rest, False)):
            if t:
                r = p.add_run()
                r.text = t
                r.font.name, r.font.size, r.font.bold = FONT, Pt(size), b
                r.font.color.rgb = INK if b else BODY
    return tb


def picture(sl, path, x, y, w=None, h=None, border=False):
    iw, ih = Image.open(path).size
    if w and h:
        s = min(w / iw, h / ih)
        pw, ph = iw * s, ih * s
        x, y = x + (w - pw) / 2, y + (h - ph) / 2
    elif w:
        pw, ph = w, w * ih / iw
    else:
        pw, ph = h * iw / ih, h
    pic = sl.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(pw), Inches(ph))
    if border:
        pic.line.color.rgb = LINE
        pic.line.width = Pt(1)
    return x, y, pw, ph


def diagram(sl, name, x=L, y=3.0, w=CW, bottom=10.25):
    """Rendered figure (2x PNG); asserts it stays clear of the bottom edge."""
    iw, ih = Image.open(PNG / f"{name}.png").size
    ph = w * ih / iw
    assert y + ph <= bottom, f"{name}: ends at {y + ph:.2f} in"
    return picture(sl, PNG / f"{name}.png", x, y, w=w)


def crop(src, box, name):
    out = CROPS / name
    Image.open(src).convert("RGB").crop(box).save(out, quality=92)
    return out


PAGE = [0]


def content(title, sub):
    sl = clone(CONTENT_SRC)
    PAGE[0] += 1
    set_text(find(sl, r"^Problem Statement$"), title, size=64, color=BLACK, bold=True, width=16.2)
    set_text(find(sl, r"^Background$"), sub, size=26, color=BODY, bold=True, width=16.0)
    set_text(find(sl, r"^\d+$"), str(PAGE[0] + 1), font=FONT)
    drop(find(sl, r"research group"))
    return sl


# ── 1. title ─────────────────────────────────────────────────────────────────
sl = clone(TITLE_SRC)
set_text(find(sl, r"Mid - Term"), "Seed Recommendation", size=64, color=INK, bold=True)
text(sl, 0, 3.25, 20, 0.7, "Final MTP Presentation", 28, BODY, align=PP_ALIGN.CENTER)
by = find(sl, r"^By")
tf = by.text_frame
for p, t in zip(tf.paragraphs[1:], ["Shreshth Verma (2025MCS2094)", "Khushi Deshmukh (2025MCS2104)"]):
    for r in p.runs[1:]:
        r._r.getparent().remove(r._r)
    p.runs[0].text = t
by.left, by.width = Inches(13.4), Inches(6.2)
for sh in (find(sl, r"^Supervisor"), by):
    for p in sh.text_frame.paragraphs:
        for r in p.runs:
            r.font.name = FONT

# ── 2. problem ───────────────────────────────────────────────────────────────
sl = content("Problem Statement", "Where else will a proven variety do well?")
bullets(sl, L, 3.0, CW, 2.5, [
    ("Claims, not evidence: ", "each registered variety lists recommended regions, usually whole states, "
     "not linked to any climate or soil data."),
    ("No way to transfer success: ", "nothing finds other districts whose environment matches where a "
     "variety is already proven."),
], size=24, after=12)
diagram(sl, "formulation", y=5.85)

# ── 3. system overview ───────────────────────────────────────────────────────
sl = content("System Overview", "Two data pipelines feed one scoring layer")
diagram(sl, "arch", y=3.05)

# ── 4. extraction ────────────────────────────────────────────────────────────
sl = content("Data Extraction", "Journal PDF → one JSON record per variety")
diagram(sl, "pdf", y=3.0)
text(sl, L, 7.45, 7.6, 0.45, "OUTPUT RECORD (SHORTENED)", 18, INK, bold=True)
box = sl.shapes.add_shape(1, Inches(L), Inches(7.95), Inches(7.6), Inches(1.95))
box.fill.solid(); box.fill.fore_color.rgb = BOXBG
box.line.color.rgb = LINE; box.line.width = Pt(1); box.shadow.inherit = False
code = text(sl, L + 0.15, 8.05, 7.3, 1.8, ['{ "denomination": "…", "crop_name": "Rice",',
                                         '  "maturity": "…", "states": […], "districts": […],',
                                         '  "dus_candidate": {…}, "agronomic_attributes": {…} }'],
            16, INK, font="Consolas")
code.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
text(sl, 10.9, 7.45, 7.7, 0.45, "IN THE DATABASE TODAY", 18, INK, bold=True)
bullets(sl, 10.9, 7.95, 7.7, 2.0, [
    ("6,161 ", "records from 64 journal issues (2020–2026)"),
    ("139 ", "crops, 2,064 rice records"),
    ("2,358 ", "records name districts: the proven districts"),
], size=20, after=6)

# ── 5. climate data ──────────────────────────────────────────────────────────
sl = content("Climate Data", "From a global raster to fixed-length vectors per district")
diagram(sl, "climate", y=3.25)

# ── 6. climate similarity ────────────────────────────────────────────────────
sl = content("Climate Similarity", "Compare two vectors, then score the whole district")
diagram(sl, "climsim", y=3.25)

# ── 7. soil similarity ───────────────────────────────────────────────────────
sl = content("Soil Similarity", "Soil types → soil vector per district → soft cosine")
diagram(sl, "soilflow", y=3.0)
soil = crop(DOCS / "midterm" / "screenshots" / "soil_map.png", (1030, 230, 2110, 1210), "soil_map.png")
picture(sl, soil, L, 4.75, 5.9, 5.35, border=True)
diagram(sl, "soilvec", x=9.0, y=4.75, w=9.6, bottom=10.3)

# ── 8. choosing K ────────────────────────────────────────────────────────────
sl = content("Choosing K = 25 Soil Types", "K-means run for K = 2 to 150 on all 50 million soil pixels")
diagram(sl, "kcurve", y=3.3)

# ── 9. combined + result ─────────────────────────────────────────────────────
sl = content("Combined Score and Result", "Climate and soil, combined with a geometric mean")
diagram(sl, "gm", x=L, y=3.2, w=7.3)
mp = crop(DOCS / "figures" / "presentation" / "scoring_map.jpg", (0, 60, 1600, 910), "scoring_map.jpg")
_, _, _, ph = picture(sl, mp, 10.4, 3.2, w=8.2, border=True)
text(sl, 10.4, 3.2 + ph + 0.15, 8.2, 1.2, "District Scoring app: pick a district where a variety is proven; "
     "every district in India is ranked on a map and in a table.", 18, BODY, italic=True)

# ── 10. what's next ───────────────────────────────────────────────────────────
sl = content("What’s Next ?", "Upcoming work")
bullets(sl, L + 0.2, 3.0, CW - 0.2, 4.6, [
    ("Variety-level filters (in progress): ", "a similar district is not enough; the variety's own traits "
     "from PPVFRA records (duration, height, heat and drought tolerance) must also fit the district's "
     "weather. Design still being worked out."),
    ("Agentic extraction: ", "an AI agent that adds new fields and ingests more PDFs and other sources."),
    ("More crops and traits, ", "and scoring refinements (feature weights, softer matching)."),
], size=24, after=16)
text(sl, L, 6.75, 8, 0.55, "Limitations", 26, BODY, bold=True)
bullets(sl, L + 0.2, 7.35, CW - 0.2, 1.9, [
    "Tolerances and limits come from research papers; not yet reviewed by domain experts.",
    "Rankings cannot be verified yet: there is no ground-truth data.",
], size=24, after=8)

# ── 11. thank you ────────────────────────────────────────────────────────────
sl = clone(TITLE_SRC)
set_text(find(sl, r"Mid - Term"), "Thank You", size=72, color=INK, bold=True)
text(sl, 0, 3.35, 20, 0.7, "Questions?", 28, BODY, align=PP_ALIGN.CENTER)
drop(find(sl, r"^Supervisor"))
drop(find(sl, r"^By"))

# ── remove the mid-term slides ───────────────────────────────────────────────
ids = prs.slides._sldIdLst
for s in ORIG:
    for sid in list(ids):
        if prs.part.related_part(sid.rId) is s.part:
            prs.part.drop_rel(sid.rId)
            ids.remove(sid)

# ── speaker notes from the script ────────────────────────────────────────────
script = (HERE / "presentation_script.txt").read_text(encoding="utf8").split("LIKELY QUESTIONS")[0]
blocks = re.split(r"=+\nSLIDE \d+ - [^\n]*\n=+\n", script)[1:]
assert len(blocks) == len(prs.slides), (len(blocks), len(prs.slides))
for s, b in zip(prs.slides, blocks):
    t = re.sub(r"=+\s*$", "", b).strip()
    s.notes_slide.notes_text_frame.text = re.sub(r"(?<!\n)\n(?!\n)", " ", t)

out = HERE / "Final_MTP_Presentation.pptx"
prs.save(out)
print(f"wrote {out} ({len(prs.slides)} slides)")
