"""
Thesis presentation "Seed Recommendation" — full-thesis deck, 15 slides, focus on scoring.
Same simple style as docs/midterm/build_midterm_simple.py (heading + sub-heading + one visual).
Run: py docs/final/build_final_deck.py  ->  docs/final/Thesis_Seed_Recommendation.pptx

Numbers come from docs/presentation.html (see docs/thesis_presentation_outline.md for which slide).
Images: docs/figures/presentation/*.jpg, docs/midterm/screenshots/*.png, and _img/emb*.jpg
(pulled out of presentation.html's embedded base64 images).
"""

from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = Path(__file__).parent
DOCS = HERE.parent
IMG, CROPS = HERE / "_img", HERE / "_crops"
CROPS.mkdir(exist_ok=True)
FIG = DOCS / "figures" / "presentation"
SHOTS = DOCS / "midterm" / "screenshots"

FONT, MONO, HEAD = "Calibri", "Consolas", "Cambria"
# sober palette: ink navy + slate + muted brass, square corners, hairline borders
INK = RGBColor(0x1B, 0x25, 0x33)
BODY = RGBColor(0x3B, 0x42, 0x50)
MUTED = RGBColor(0x7B, 0x82, 0x90)
NAVY = RGBColor(0x1F, 0x3A, 0x5F)
NAVY_DK = RGBColor(0x16, 0x28, 0x3F)
SLATE = RGBColor(0x4A, 0x55, 0x68)
STEEL = RGBColor(0x8C, 0x95, 0xA3)
BRASS = RGBColor(0x9A, 0x7B, 0x4F)
TINT = RGBColor(0xF3, 0xF5, 0xF8)
STONE = RGBColor(0xF4, 0xF1, 0xEA)
GREEN, GREEN_DK, GREEN_BG, GREEN_MID = NAVY, NAVY_DK, TINT, RGBColor(0xB9, 0xC4, 0xD2)
BLUE, BLUE_BG = SLATE, RGBColor(0xFF, 0xFF, 0xFF)
BROWN, BROWN_BG = SLATE, RGBColor(0xFF, 0xFF, 0xFF)
VIOLET, VIOLET_BG = SLATE, RGBColor(0xFF, 0xFF, 0xFF)
AMBER, AMBER_BG = BRASS, STONE
RED, RED_BG = BRASS, STONE
GREY_BG = TINT
LINE = RGBColor(0xD5, 0xDA, 0xE1)
ARROW = STEEL
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
DARK = TINT
CODE = INK

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]
TOTAL = 15


def nb(t):
    """keep numbers and their units on one line"""
    return t.replace(" %", " %").replace(" °C", " °C").replace(" mm", " mm")


# ── helpers ──────────────────────────────────────────────────────────────────
def rect(sl, x, y, w, h, fill, line=None, dashed=False, rounded=False, line_w=1.25, shape=None):
    kind = shape or MSO_SHAPE.RECTANGLE
    s = sl.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(line_w)
        if dashed:
            s.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    s.shadow.inherit = False
    return s


def text(sl, x, y, w, h, t, size, color=INK, bold=False, italic=False, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, font=FONT, margin=None):
    tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    if margin is not None:
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(margin)
    for i, ln in enumerate(t if isinstance(t, list) else [t]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        runs = ln if isinstance(ln, tuple) else ((ln, bold, color),)
        for rt, rb, rc in runs:
            r = p.add_run()
            r.text = nb(rt)
            r.font.name, r.font.size, r.font.bold, r.font.italic = font, Pt(size), rb, italic
            r.font.color.rgb = rc
    return tb


def points(sl, x, y, w, h, items, size=17, after=9, bullet=GREEN):
    """items: list of (bold_lead, rest) or plain str. Square bullets."""
    tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, it in enumerate(items):
        lead, rest = it if isinstance(it, tuple) else ("", it)
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.line_spacing = 1.1
        p.space_after = Pt(after)
        r = p.add_run()
        r.text = "■  "
        r.font.name, r.font.size, r.font.color.rgb = FONT, Pt(size * 0.55), bullet
        for t, b in ((lead, True), (rest, False)):
            if t:
                r = p.add_run()
                r.text = nb(t)
                r.font.name, r.font.size, r.font.bold = FONT, Pt(size), b
                r.font.color.rgb = INK if b else BODY
    return tb


def box(sl, x, y, w, h, title, sub=None, accent=GREEN, bg=GREEN_BG, dashed=False, ts=15, ss=12.5):
    rect(sl, x, y, w, h, bg, line=accent, dashed=dashed, line_w=1.0)
    tb = sl.shapes.add_textbox(Inches(x + 0.06), Inches(y + 0.04), Inches(w - 0.12), Inches(h - 0.08))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    paras = [(title, ts, True, INK)] + ([(sub, ss, False, BODY)] if sub else [])
    for i, (t, sz, b, c) in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = t
        r.font.name, r.font.size, r.font.bold = FONT, Pt(sz), b
        r.font.color.rgb = c


def arrow(sl, x1, y1, x2, y2, color=ARROW, width=2.0, dashed=False):
    c = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    if dashed:
        c.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    ln = c.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))


def image(sl, path, x, y, w=None, h=None, border=True):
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


def crop(src, box_, name):
    out = CROPS / name
    Image.open(src).convert("RGB").crop(box_).save(out, quality=92)
    return out


def table(sl, x, y, w, rows, col_w, size=13, row_h=0.36, head_fill=GREEN_DK, highlight=None, left_cols=(0,)):
    """rows[0] is the header. highlight: {row_index: fill}."""
    shp = sl.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(row_h * len(rows)))
    tbl = shp.table
    tblPr = tbl._tbl.tblPr
    style = tblPr.find(qn("a:tableStyleId"))
    if style is None:
        style = tblPr.makeelement(qn("a:tableStyleId"), {})
        tblPr.append(style)
    style.text = "{5940675A-B579-460E-94D1-54222C63F5DA}"  # "No Style, Table Grid"
    for j, cw in enumerate(col_w):
        tbl.columns[j].width = Inches(cw)
    for i, row in enumerate(rows):
        tbl.rows[i].height = Inches(row_h)
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            fill = head_fill if i == 0 else (highlight or {}).get(i, WHITE if i % 2 else GREY_BG)
            cell.fill.solid()
            cell.fill.fore_color.rgb = fill
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if j in left_cols else PP_ALIGN.CENTER
            r = p.add_run()
            r.text = str(val)
            r.font.name, r.font.size = FONT, Pt(size)
            r.font.bold = i == 0
            r.font.color.rgb = WHITE if i == 0 else INK
    return tbl


def style_chart(ch, size=12):
    ch.font.name, ch.font.size = FONT, Pt(size)
    ch.font.color.rgb = BODY


PAGE = [1]


def content_slide(title, subtitle=None, notes=None):
    sl = prs.slides.add_slide(BLANK)
    PAGE[0] += 1
    text(sl, 0.62, 0.32, 12.1, 0.7, title, 32, INK, bold=True, font=HEAD)
    if subtitle:
        text(sl, 0.64, 0.95, 12.1, 0.45, subtitle, 17, SLATE, italic=True)
    rect(sl, 0.62, 7.0, 12.1, 0.012, LINE)
    text(sl, 0.62, 7.05, 8, 0.3, "Seed Recommendation  ·  MTP Thesis Presentation", 10, MUTED)
    text(sl, 11.7, 7.03, 1.02, 0.35, f"{PAGE[0]} / {TOTAL}", 12, GREEN, bold=True, align=PP_ALIGN.RIGHT)
    if notes:
        sl.notes_slide.notes_text_frame.text = notes
    return sl


def side_panel_slide(big, small):
    sl = prs.slides.add_slide(BLANK)
    rect(sl, 0, 0, 4.4, 7.5, GREEN_DK)
    text(sl, 0.55, 0.9, 3.5, 1.6, big, 30, WHITE, bold=True)
    text(sl, 0.55, 2.85, 3.5, 0.4, small, 15, GREEN_MID)
    text(sl, 0.55, 5.9, 3.6, 1.0, ["Indian Institute of", "Technology Delhi"], 15, WHITE, bold=True)
    return sl


def card(sl, x, y, w, h, head, body, accent=GREEN, bg=GREY_BG, hs=18, bs=14.5, num=None):
    rect(sl, x, y, w, h, bg, line=LINE, line_w=0.75)
    tx = x + 0.25
    if num:
        c = rect(sl, x + 0.22, y + 0.22, 0.5, 0.5, accent, shape=MSO_SHAPE.RECTANGLE)
        text(sl, x + 0.22, y + 0.22, 0.5, 0.5, num, 16, WHITE, bold=True, align=PP_ALIGN.CENTER,
             anchor=MSO_ANCHOR.MIDDLE, margin=0)
        tx = x + 0.88
    text(sl, tx, y + 0.2, w - (tx - x) - 0.2, 0.55, head, hs, INK, bold=True)
    text(sl, tx, y + 0.72, w - (tx - x) - 0.2, h - 0.8, body, bs, BODY)


# ── 1. title ─────────────────────────────────────────────────────────────────
sl = side_panel_slide(["MTP", "Thesis", "Presentation"], "November 2026")
text(sl, 5.1, 1.5, 7.7, 1.0, "Seed Recommendation", 44, INK, bold=True, font=HEAD)
text(sl, 5.1, 2.5, 7.7, 1.2, "Finding where a crop variety will grow well, from district climate, soil and "
     "variety traits", 23, NAVY)
text(sl, 5.1, 4.7, 3.9, 1.6, ["Presented by", "Shreshth Verma (2025MCS2094)", "Khushi Deshmukh (2025MCS2104)"], 16, BODY)
text(sl, 9.1, 4.7, 3.9, 1.6, ["Supervisor", "Prof. Aaditeshwar Seth", "Dept. of Computer Science & Engg."], 16, BODY)

# ── 2. problem ───────────────────────────────────────────────────────────────
DG = HERE / "diagrams" / "png"


def diagram(sl, name, y=1.6, h=None, center=True):
    """Place a rendered diagram (1180 px wide = 11.8 in) without a border.
    center=True: centre it vertically between y and the footer line."""
    iw, ih = Image.open(DG / f"{name}.png").size
    ph = 11.8 * ih / iw
    if center:
        y = y + max(0.0, (6.85 - y - ph) / 2)
    assert y + ph <= 6.95, f"{name} runs into the footer"
    image(sl, DG / f"{name}.png", 0.75, y, w=11.8, border=False)


sl = content_slide("The Problem", "A variety does well somewhere. Where else will it do well?")
points(sl, 0.75, 1.65, 11.8, 1.5, [
    ("Claims, not evidence: ", "each registered variety lists recommended regions, usually whole states, declared "
     "by the applicant and not linked to any environmental data."),
    ("No way to transfer success: ", "nothing finds other districts whose environment matches the places where a "
     "variety is already proven."),
], size=17, after=8)
diagram(sl, "formulation", y=3.45, center=False)

# ── 3. architecture ──────────────────────────────────────────────────────────
sl = content_slide("System Architecture", "Two data pipelines feed one scoring layer")
diagram(sl, "arch", y=1.6, h=5.25)

# ── 4. pdf → json ────────────────────────────────────────────────────────────
sl = content_slide("Extraction: Journal PDF → JSON Records", "One record per variety, built in small, checkable steps")
diagram(sl, "pdf", y=1.55, center=False)
text(sl, 0.75, 4.95, 5.6, 0.35, "OUTPUT RECORD (SHORTENED)", 12, NAVY, bold=True)
rect(sl, 0.75, 5.3, 5.6, 1.35, GREY_BG, line=LINE, line_w=0.75)
text(sl, 0.9, 5.37, 5.4, 1.2, ['{ "denomination": "…", "crop_name": "Rice",',
                              '  "maturity": "…", "states": […], "districts": […],',
                              '  "dus_candidate": {…}, "agronomic_attributes": {…} }'], 11.5, CODE, font=MONO,
     anchor=MSO_ANCHOR.MIDDLE)
text(sl, 6.75, 4.95, 5.8, 0.35, "IN THE DATABASE TODAY", 12, NAVY, bold=True)
text(sl, 6.75, 5.3, 5.8, 1.35, [
    (("64", True, INK), (" journal issues (2020–2026)  ·  ", False, BODY), ("6,161", True, INK), (" records", False, BODY)),
    (("139", True, INK), (" crops  ·  ", False, BODY), ("2,064", True, INK), (" rice records", False, BODY)),
    (("2,358", True, INK), (" records with district-level regions", False, BODY)),
], 13.5)

# ── 5. climate ───────────────────────────────────────────────────────────────
sl = content_slide("Climate → Feature Vectors", "From a global raster to fixed-length vectors per district")
diagram(sl, "climate", y=1.65, h=4.8)

# ── 6. two seasons ───────────────────────────────────────────────────────────
sl = content_slide("Comparing Two Climate Vectors", "Proven district vs candidate district, one growing season each, feature by feature")
diagram(sl, "match", y=1.85, h=4.5)

# ── 7. district score ────────────────────────────────────────────────────────
sl = content_slide("From Vector Matches to a District Score", "Has each recent year of the candidate district been seen in the proven district?")
diagram(sl, "coverage", y=1.75, h=4.8)

# ── 8. soil types ────────────────────────────────────────────────────────────
sl = content_slide("Soil → Soil Types", "Group every location in India into a small set of soil types")
diagram(sl, "soilflow", y=1.55, center=False)
img = crop(SHOTS / "soil_map.png", (1030, 230, 2110, 1210), "soil_map.png")
image(sl, img, 0.75, 2.9, 4.3, 3.95)
points(sl, 5.6, 3.05, 7.0, 3.8, [
    ("One clustering for the whole country: ", "soil type 21 means the same soil in every district."),
    ("Number of types: ", "picked where adding more types stops adding much (K = 25)."),
    ("Done once, offline: ", "the result is a soil-type map that later steps only read."),
], size=17, after=16)

# ── 9. soil similarity ───────────────────────────────────────────────────────
sl = content_slide("Soil Similarity Between Districts", "Each district becomes a soil vector: how much of each soil type it has")
diagram(sl, "soilvec", y=1.7, h=4.8)

# ── 10. combined ─────────────────────────────────────────────────────────────
sl = content_slide("Combining Climate and Soil", "Geometric mean, not the average: a district must match on both")
diagram(sl, "gm", y=1.85, h=4.4)

# ── 11. beyond similarity ────────────────────────────────────────────────────
sl = content_slide("Beyond Similarity: Variety Traits", "A similar place is not enough; the variety itself must fit")
diagram(sl, "traits", y=1.65, h=4.9)

# ── 12. filters ──────────────────────────────────────────────────────────────
sl = content_slide("Filters: From Similar Districts to Suitable Ones", "Filters refine the ranking for one variety")
diagram(sl, "funnel", y=1.7, h=4.8)

# ── 13. applications ─────────────────────────────────────────────────────────
sl = content_slide("Applications", "Two web apps on the same scoring and filters")
img = crop(FIG / "scoring_map.jpg", (0, 60, 1600, 910), "scoring_map_wide.jpg")
for x, im, head, body in [
    (0.75, img, "District Scoring", "Pick a district where a variety does well. See every district ranked on a "
     "map and table, with warnings."),
    (6.85, IMG / "emb4.jpg", "Farmer App", "Tap your district, answer up to five questions, and get rice "
     "varieties ranked for you. English and Hindi.")]:
    image(sl, im, x, 1.65, 5.75, 3.3)
    text(sl, x, 5.15, 5.75, 0.4, head, 18, INK, bold=True)
    text(sl, x, 5.6, 5.75, 1.2, body, 14.5, BODY)

# ── 14. future scope & limitations ───────────────────────────────────────────
sl = content_slide("Future Scope and Limitations")
text(sl, 0.75, 1.2, 7.4, 0.4, "FUTURE SCOPE", 13, NAVY, bold=True)
for i, (h, b) in enumerate([
    ("Agentic extraction", "An AI agent that adds new fields when needed and ingests more PDFs and other sources."),
    ("More traits in filters", "More variety traits turned into checks."),
    ("More crops", "Crop settings and rules are config, so new crops plug in."),
    ("Scoring refinements", "Feature weights and softer matching.")]):
    y = 1.6 + i * 1.3
    rect(sl, 0.75, y, 7.4, 1.15, WHITE, line=LINE, line_w=0.75)
    text(sl, 0.95, y + 0.1, 7.0, 0.4, h, 16, INK, bold=True)
    text(sl, 0.95, y + 0.52, 7.0, 0.6, b, 13.5, BODY)
text(sl, 8.6, 1.2, 4.0, 0.4, "LIMITATIONS", 13, BRASS, bold=True)
for i, (h, b) in enumerate([
    ("Unreviewed thresholds", "Filter limits are taken from research papers; we are not fully sure of their "
     "reliability."),
    ("Rankings not yet verifiable", "There is no ground truth yet to check the ranked districts against.")]):
    y = 1.6 + i * 2.6
    rect(sl, 8.6, y, 4.0, 2.45, STONE, line=LINE, line_w=0.75)
    text(sl, 8.8, y + 0.15, 3.6, 0.8, h, 16, INK, bold=True)
    text(sl, 8.8, y + 0.95, 3.6, 1.4, b, 13.5, BODY)

# ── 15. thank you ────────────────────────────────────────────────────────────
sl = side_panel_slide(["MTP", "Thesis", "Presentation"], "Seed Recommendation")
text(sl, 5.1, 2.9, 7.7, 1.4, "Thank You", 60, INK, bold=True, font=HEAD)

# speaker notes from the script, one block per slide
import re as _re
_script = (HERE / "presentation_script.txt").read_text(encoding="utf8").split("IF SHORT ON TIME")[0]
_blocks = _re.split(r"=+\nSLIDE \d+ - [^\n]*\n=+\n", _script)[1:]
for _sl, _b in zip(prs.slides, _blocks):
    _txt = _re.sub(r"=+\s*$", "", _b).strip()
    # join wrapped lines, keep blank lines between paragraphs
    _sl.notes_slide.notes_text_frame.text = _re.sub(r"(?<!\n)\n(?!\n)", " ", _txt)

out = HERE / "Thesis_Seed_Recommendation.pptx"
prs.save(out)
print(f"wrote {out} ({len(prs.slides)} slides)")
