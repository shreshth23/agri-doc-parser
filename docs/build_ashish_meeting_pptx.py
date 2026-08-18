"""
Builds ashish-meeting.pptx from the reviewed content of ashish-meeting.html.
Run: python3 docs/build_ashish_meeting_pptx.py
Regenerate whenever the HTML deck (docs/ashish-meeting.html) is revised —
this script is the source of truth for the pptx, not the other way round.
"""

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.dml import MSO_LINE_DASH_STYLE

# ── palette (matches docs/ashish-meeting.html) ────────────────────────────
DARK      = RGBColor(0x11, 0x11, 0x11)
SUBTLE    = RGBColor(0x88, 0x88, 0x88)
BODY      = RGBColor(0x44, 0x44, 0x44)
BODY_L    = RGBColor(0x66, 0x66, 0x66)
LIGHT_BG  = RGBColor(0xF9, 0xF9, 0xF9)
LIGHT_BG2 = RGBColor(0xF5, 0xF5, 0xF5)
BORDER    = RGBColor(0xE0, 0xE0, 0xE0)
WHITE     = RGBColor(0xFF, 0xFF, 0xFF)
BLUE      = RGBColor(0x3B, 0x82, 0xF6)
BLUE_BG   = RGBColor(0xF4, 0xF8, 0xFF)
BLUE_TAG_BG, BLUE_TAG_TX = RGBColor(0xE3, 0xF2, 0xFD), RGBColor(0x15, 0x65, 0xC0)
OK_BG, OK_TX       = RGBColor(0xE8, 0xF5, 0xE9), RGBColor(0x2E, 0x7D, 0x32)
WARN_BG, WARN_TX   = RGBColor(0xFF, 0xF8, 0xE1), RGBColor(0xF5, 0x7F, 0x17)
RED = RGBColor(0xC6, 0x28, 0x28)
GREEN = RGBColor(0x1B, 0x5E, 0x20)
HM_LOW, HM_HIGH = (0xCD, 0xE2, 0xFB), (0x0D, 0x36, 0x6B)

FONT = "Calibri"
MONO = "Consolas"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


def slide():
    return prs.slides.add_slide(BLANK)


def _noshadow(shape):
    shape.shadow.inherit = False


def rect(sl, x, y, w, h, fill=None, line=None, line_w=0.75, rounded=False, radius=0.06):
    shp = sl.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE,
        Inches(x), Inches(y), Inches(w), Inches(h),
    )
    if rounded:
        try:
            shp.adjustments[0] = radius
        except Exception:
            pass
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(line_w)
    _noshadow(shp)
    return shp


def textbox(sl, x, y, w, h, runs, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
            line_spacing=1.15, wrap=True, autosize=False, para_gap=None):
    """runs: list of paragraphs; each paragraph is a list of (text, opts) run tuples,
    or a plain string (treated as a single run with default opts)."""
    box = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(0.03)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    if isinstance(runs, str):
        runs = [[(runs, {})]]
    for i, para in enumerate(runs):
        if isinstance(para, str):
            para = [(para, {})]
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        if i > 0 and para_gap:
            p.space_before = Pt(para_gap)
        for text, opts in para:
            r = p.add_run()
            r.text = text
            r.font.name = opts.get("font", FONT)
            r.font.size = Pt(opts.get("size", 12))
            r.font.bold = opts.get("bold", False)
            r.font.italic = opts.get("italic", False)
            r.font.color.rgb = opts.get("color", BODY)
    return box


def heading(sl, x, y, w, text, size=28, color=DARK, bold=True):
    return textbox(sl, x, y, w, 0.55, [[(text, {"size": size, "bold": bold, "color": color})]])


def subtitle(sl, x, y, w, text):
    return textbox(sl, x, y, w, 0.4, [[(text, {"size": 13, "color": SUBTLE, "italic": False})]])


def title_block(sl, title, sub, title_size=27):
    heading(sl, 0.5, 0.35, 12.3, title, size=title_size)
    subtitle(sl, 0.5, 0.92, 12.3, sub)


def section_h2(sl, x, y, w, text, size=14):
    tb = textbox(sl, x, y, w, 0.32, [[(text, {"size": size, "bold": True, "color": DARK})]])
    rect(sl, x, y + 0.32, w, 0.012, fill=BORDER)
    return tb


def note_box(sl, x, y, w, h, runs, bg=LIGHT_BG, accent=RGBColor(0xBB, 0xBB, 0xBB), line_spacing=1.2):
    rect(sl, x, y, w, h, fill=bg)
    rect(sl, x, y, 0.035, h, fill=accent)
    textbox(sl, x + 0.15, y + 0.06, w - 0.28, h - 0.1, runs, line_spacing=line_spacing)


def formula_box(sl, x, y, w, h, lines, mono_size=11, accent=None, bg=LIGHT_BG):
    rect(sl, x, y, w, h, fill=bg)
    if accent:
        rect(sl, x, y, 0.035, h, fill=accent)
    paras = [[(ln, {"font": MONO, "size": mono_size, "color": RGBColor(0x22, 0x22, 0x22)})] for ln in lines]
    textbox(sl, x + 0.15, y + 0.08, w - 0.28, h - 0.14, paras, line_spacing=1.35)


def bullets(sl, x, y, w, h, items, size=12, color=BODY, bullet_char="•  "):
    paras = []
    for it in items:
        if isinstance(it, tuple):
            lead, rest = it
            paras.append([
                (bullet_char, {"size": size, "color": color}),
                (lead, {"size": size, "bold": True, "color": DARK}),
                (rest, {"size": size, "color": color}),
            ])
        else:
            paras.append([(bullet_char + it, {"size": size, "color": color})])
    box = textbox(sl, x, y, w, h, paras, line_spacing=1.25)
    for p in box.text_frame.paragraphs:
        p.space_after = Pt(5)
    return box


def tag(sl, x, y, text, bg, tx, w=None, h=0.24, size=9.5):
    w = w or (0.09 * len(text) + 0.18)
    shp = rect(sl, x, y, w, h, fill=bg, rounded=True, radius=0.35)
    tf = shp.text_frame
    tf.margin_left = tf.margin_right = Inches(0.03)
    tf.margin_top = tf.margin_bottom = Inches(0.0)
    tf.word_wrap = False
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.bold = True
    r.font.name = FONT
    r.font.color.rgb = tx
    return w


def table(sl, x, y, w, h, header, rows, col_w=None, header_size=9.5, body_size=10.5,
          zebra=True, header_bg=LIGHT_BG2, header_tx=RGBColor(0x77, 0x77, 0x77)):
    n_rows = len(rows) + 1
    n_cols = len(header)
    gshape = sl.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(w), Inches(h))
    tbl = gshape.table
    tbl.first_row = False
    tbl.horz_banding = False
    if col_w:
        total = sum(col_w)
        for i, cw in enumerate(col_w):
            tbl.columns[i].width = Inches(w * cw / total)
    for j, htext in enumerate(header):
        cell = tbl.cell(0, j)
        cell.fill.solid()
        cell.fill.fore_color.rgb = header_bg
        cell.margin_left = cell.margin_right = Inches(0.08)
        cell.margin_top = cell.margin_bottom = Inches(0.03)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        r = p.add_run()
        r.text = htext.upper()
        r.font.size = Pt(header_size)
        r.font.bold = True
        r.font.name = FONT
        r.font.color.rgb = header_tx
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = tbl.cell(i + 1, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = WHITE if (i % 2 == 0 or not zebra) else LIGHT_BG
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.margin_top = cell.margin_bottom = Inches(0.035)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            if isinstance(val, tuple):
                text, opts = val
            else:
                text, opts = val, {}
            p = tf.paragraphs[0]
            r = p.add_run()
            r.text = text
            r.font.size = Pt(opts.get("size", body_size))
            r.font.bold = opts.get("bold", False)
            r.font.name = opts.get("font", FONT)
            r.font.color.rgb = opts.get("color", BODY)
    return gshape


def pipeline(sl, x, y, w, steps, box_h=0.85):
    n = len(steps)
    arrow_w = 0.32
    box_w = (w - arrow_w * (n - 1)) / n
    cx = x
    for i, (icon, label, sub) in enumerate(steps):
        rect(sl, cx, y, box_w, box_h, fill=LIGHT_BG2, line=BORDER, line_w=0.75, rounded=True, radius=0.08)
        paras = [[(label, {"size": 10.5, "bold": True, "color": RGBColor(0x33, 0x33, 0x33)})]]
        if sub:
            paras.append([(sub, {"size": 8.5, "color": SUBTLE})])
        textbox(sl, cx + 0.04, y + 0.06, box_w - 0.08, box_h - 0.1, paras,
                align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, line_spacing=1.05)
        cx += box_w
        if i < n - 1:
            textbox(sl, cx, y, arrow_w, box_h, [[("→", {"size": 14, "color": RGBColor(0xBB, 0xBB, 0xBB)})]],
                    align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
            cx += arrow_w


def progress_bar(sl, x, y, w, pct, label, h=0.14):
    rect(sl, x, y, w, h, fill=RGBColor(0xEE, 0xF2, 0xF8), rounded=True, radius=0.5)
    fw = max(w * pct / 100.0, h)
    grad = rect(sl, x, y, fw, h, rounded=True, radius=0.5)
    grad.fill.gradient()
    stops = grad.fill.gradient_stops
    stops[0].color.rgb = BLUE
    stops[0].position = 0.0
    stops[1].color.rgb = RGBColor(0x7C, 0x5F, 0xE6)
    stops[1].position = 1.0
    grad.line.fill.background()
    textbox(sl, x + w + 0.1, y - 0.06, 1.1, 0.3, [[(label, {"size": 13, "bold": True, "color": RGBColor(0x15, 0x65, 0xC0)})]],
            anchor=MSO_ANCHOR.MIDDLE)


def page_no(sl, n, total):
    textbox(sl, 12.5, 7.12, 0.6, 0.3, [[(f"{n}/{total}", {"size": 9, "color": SUBTLE})]], align=PP_ALIGN.RIGHT)


# ── heatmap grid (native shapes, matches the HTML mini-hm component) ──────
def heatmap(sl, x0, y0, matrix, col_labels, row_labels, cell=0.42, gap=0.045, rowlabel_w=0.5, header_h=0.3):
    for j, (lab, covered) in enumerate(col_labels):
        cx = x0 + rowlabel_w + j * (cell + gap)
        color = GREEN if covered else RED
        mark = "\u2713" if covered else "\u2717"
        textbox(sl, cx - 0.1, y0, cell + 0.2, header_h,
                [[(f"{lab} {mark}", {"size": 8.5, "bold": True, "color": color})]],
                align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.BOTTOM, wrap=False)
    for i, (lab, covered) in enumerate(row_labels):
        ry = y0 + header_h + i * (cell + gap)
        if covered is None:
            color = RGBColor(0x88, 0x88, 0x88)
            text = lab
        else:
            color = GREEN if covered else RGBColor(0x99, 0x99, 0x99)
            mark = "\u2713" if covered else "\u2717"
            text = f"{lab} {mark}"
        textbox(sl, x0 - 0.15, ry, rowlabel_w + 0.07, cell,
                [[(text, {"size": 8.5, "bold": True, "color": color})]],
                align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE, wrap=False)
    for i, row in enumerate(matrix):
        for j, (rgb, checked) in enumerate(row):
            cx = x0 + rowlabel_w + j * (cell + gap)
            ry = y0 + header_h + i * (cell + gap)
            c = rect(sl, cx, ry, cell, cell, fill=RGBColor(*rgb), rounded=True, radius=0.18)
            if checked:
                tf = c.text_frame
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(0)
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.CENTER
                r = p.add_run()
                r.text = "\u2713"
                r.font.size = Pt(12)
                r.font.bold = True
                r.font.color.rgb = WHITE
    total_w = rowlabel_w + 6 * cell + 5 * gap
    total_h = header_h + 6 * cell + 5 * gap
    return total_w, total_h


def heatmap_legend(sl, x, y, w=1.6):
    textbox(sl, x, y, 0.3, 0.2, [[("0%", {"size": 8.5, "color": SUBTLE})]], align=PP_ALIGN.LEFT)
    bar = rect(sl, x + 0.32, y + 0.02, w, 0.1, rounded=True, radius=0.5)
    bar.fill.gradient()
    st = bar.fill.gradient_stops
    st[0].color.rgb = RGBColor(*HM_LOW); st[0].position = 0.0
    st[1].color.rgb = RGBColor(*HM_HIGH); st[1].position = 1.0
    bar.line.fill.background()
    textbox(sl, x + 0.32 + w + 0.05, y, 0.4, 0.2, [[("100%", {"size": 8.5, "color": SUBTLE})]])
    textbox(sl, x + 0.32 + w + 0.55, y, 2.6, 0.2,
            [[("\u00b7  \u2713 = match at threshold", {"size": 8.5, "color": SUBTLE})]])


def step_diagram(sl, x, y, w=3.1, h=1.55):
    ax0, ax1 = x + 0.35, x + w - 0.1
    ay0, ay1 = y + 0.15, y + h - 0.25
    mid = x + 0.35 + (ax1 - ax0) * 0.5
    sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(ax0), Inches(ay1), Inches(ax1), Inches(ay1)).line.color.rgb = BORDER
    sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(ax0), Inches(ay0), Inches(ax0), Inches(ay1)).line.color.rgb = BORDER
    dash = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(mid), Inches(ay0), Inches(mid), Inches(ay1))
    dash.line.color.rgb = RGBColor(0xCC, 0xCC, 0xCC)
    dash.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    for seg in [((ax0, ay0), (mid, ay0)), ((mid, ay0), (mid, ay1)), ((mid, ay1), (ax1, ay1))]:
        (x1, y1), (x2, y2) = seg
        c = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
        c.line.color.rgb = BLUE
        c.line.width = Pt(2)
    textbox(sl, x, ay0 - 0.14, 0.4, 0.2, [[("1", {"size": 9, "color": SUBTLE})]])
    textbox(sl, x, ay1 - 0.1, 0.4, 0.2, [[("0", {"size": 9, "color": SUBTLE})]])
    textbox(sl, ax0 - 0.1, ay1 + 0.03, 0.5, 0.2, [[("0", {"size": 8.5, "color": SUBTLE})]], align=PP_ALIGN.CENTER)
    textbox(sl, mid - 0.35, ay1 + 0.03, 0.7, 0.2, [[("tol(c)", {"size": 8.5, "color": SUBTLE})]], align=PP_ALIGN.CENTER)
    textbox(sl, ax1 - 0.4, ay1 + 0.03, 0.6, 0.2, [[("2\u00b7tol(c)", {"size": 8.5, "color": SUBTLE})]], align=PP_ALIGN.CENTER)
    textbox(sl, x + 0.3, ay0 - 0.32, 1.6, 0.2, [[("match(c) = 1", {"size": 8.5, "color": BODY_L})]])
    textbox(sl, mid + 0.05, ay1 - 0.42, 1.7, 0.2, [[("match(c) = 0", {"size": 8.5, "color": BODY_L})]])


def weight_bars(sl, x, y, w=3.4, h=1.6):
    labels = ["s1", "s2", "s3", "s4", "s5 \u2605", "s6", "s7"]
    vals = [1, 1, 1, 1, 2, 1, 1]
    n = len(labels)
    bw = (w - 0.1 * (n - 1)) / n
    base_y = y + h - 0.3
    max_bar_h = h - 0.55
    for i, (lab, v) in enumerate(zip(labels, vals)):
        bx = x + i * (bw + 0.1)
        bar_h = max_bar_h * (v / 2.0)
        color = RGBColor(0xC6, 0x28, 0x28) if v == 2 else RGBColor(0xD8, 0xD8, 0xD8)
        rect(sl, bx, base_y - bar_h, bw, bar_h, fill=color, rounded=True, radius=0.15)
        vtext = f"{v:.1f}\u00d7"
        vcolor = RGBColor(0xC6, 0x28, 0x28) if v == 2 else BODY_L
        textbox(sl, bx - 0.05, base_y - bar_h - 0.22, bw + 0.1, 0.2,
                [[(vtext, {"size": 8.5, "bold": v == 2, "color": vcolor})]], align=PP_ALIGN.CENTER)
        textbox(sl, bx - 0.05, base_y + 0.03, bw + 0.1, 0.2,
                [[(lab, {"size": 8.5, "bold": v == 2, "color": vcolor})]], align=PP_ALIGN.CENTER)


TOTAL_SLIDES = 10

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 1 — The Problem
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "The Problem We're Solving", "Why \u201cclimate similarity\u201d matters for recommending crop varieties")
LX, RX, CW = 0.5, 6.75, 6.05
section_h2(s, LX, 1.55, CW, "The situation")
textbox(s, LX, 1.98, CW, 0.7,
        [[("A rice variety gets registered as suitable for a specific district \u2014 its performance there is proven, "
           "on record. The natural next question:", {"size": 12.5})]], line_spacing=1.3)
note_box(s, LX, 2.68, CW, 0.55, [[("\u201cWhere else could this variety succeed?\u201d", {"size": 14, "italic": True, "color": RGBColor(0x33,0x33,0x33)})]])
textbox(s, LX, 3.35, CW, 1.9,
        [
            [("Answering that well means finding other districts whose climate \u2014 rainfall, temperature, humidity, "
              "soil moisture \u2014 actually resembles the one place we know it works, stage by stage through the "
              "growing season.", {"size": 12.5})],
            [("Recommending a variety to a district with a very different climate risks poor yields, crop failure, "
              "or wasted farmer investment.", {"size": 12.5})],
        ], line_spacing=1.3, para_gap=14)

section_h2(s, RX, 1.55, CW, "What \u201csimilar climate\u201d has to account for")
bullets(s, RX, 2.0, CW, 2.4, [
    ("Timing \u2014 ", "the same crop stage (e.g. flowering) needs to be compared to the same stage elsewhere, not the same calendar date."),
    ("Multiple variables \u2014 ", "rainfall alone isn't enough; temperature, soil moisture, heat stress, and solar radiation all matter, at different growth stages."),
    ("Year-to-year noise \u2014 ", "one good (or bad) year shouldn't decide the answer; several years of history need to agree."),
    ("Sowing-date sensitivity \u2014 ", "the same district can look different depending on exactly when farmers sow relative to monsoon onset."),
], size=12)
textbox(s, RX, 4.75, CW, 1.0,
        [[("The two pieces of work in this talk \u2014 ", {"size": 12, "color": BODY_L}),
          ("climate-vector similarity", {"size": 12, "bold": True, "color": DARK}),
          (" and ", {"size": 12, "color": BODY_L}),
          ("district-to-district scoring", {"size": 12, "bold": True, "color": DARK}),
          (" \u2014 are how we turn that into a concrete, rankable answer.", {"size": 12, "color": BODY_L})]],
        line_spacing=1.3)
page_no(s, 1, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 2 — Two Layers, One Question
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "Two Layers, One Question", "A single comparison, and a full ranking built on top of it")

box_y, box_h, box_w, gap = 1.5, 1.55, 6.0, 0.35
for i, (ttl, sub_h, body) in enumerate([
    ("LAYER 1 \u2014 CLIMATE-VECTOR SIMILARITY", "\u201cHow alike are these two specific years?\u201d",
     "Takes one district-year's climate profile and compares it directly to another's \u2014 stage by stage, "
     "variable by variable. This is the building block everything else is made of."),
    ("LAYER 2 \u2014 DISTRICT-TO-DISTRICT SUITABILITY SCORING", "\u201cWhich whole district is the best match, overall?\u201d",
     "Takes several years of history on both sides (to smooth out one-off good/bad years) and aggregates many "
     "Layer-1 comparisons into a single ranked list of candidate districts."),
]):
    bx = 0.5 + i * (box_w + gap)
    rect(s, bx, box_y, box_w, box_h, fill=LIGHT_BG, line=BORDER, line_w=0.75, rounded=True, radius=0.04)
    textbox(s, bx + 0.22, box_y + 0.15, box_w - 0.44, 0.25, [[(ttl, {"size": 9.5, "bold": True, "color": SUBTLE})]])
    textbox(s, bx + 0.22, box_y + 0.42, box_w - 0.44, 0.35, [[(sub_h, {"size": 13.5, "bold": True, "color": DARK})]])
    textbox(s, bx + 0.22, box_y + 0.8, box_w - 0.44, 0.7, [[(body, {"size": 11.5})]], line_spacing=1.25)

flow_y1, flow_y2 = 3.55, 4.65
def three_step(y, a, b, c, border_c):
    bw = 3.1
    xs = [0.5, 4.4, 8.3]
    labels = [a, b, c]
    joins = ["vs", "\u21d2"]
    for i, lab in enumerate(labels):
        border = border_c if i == 2 else BORDER
        rect(s, xs[i], y, bw, 0.85, fill=LIGHT_BG2, line=border, line_w=1.1 if i == 2 else 0.75, rounded=True, radius=0.08)
        textbox(s, xs[i] + 0.1, y, bw - 0.2, 0.85, [[(lab[1], {"size": 12.5, "bold": True, "color": RGBColor(0x33,0x33,0x33)})]],
                align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, line_spacing=1.1)
        if i < 2:
            textbox(s, xs[i] + bw, y, 0.6, 0.85, [[(joins[i], {"size": 13, "color": SUBTLE})]], align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)

three_step(flow_y1, ("\U0001F4CD", "One source year"), ("\U0001F4CD", "One candidate year"), ("\U0001F9E9", "Layer 1 score"), BLUE)
three_step(flow_y2, ("\U0001F4C5", "Years of source history"), ("\U0001F4C5", "Years of candidate history"), ("\U0001F3C6", "Layer 2 ranking"), RGBColor(0x7C, 0x5F, 0xE6))

textbox(s, 0.5, 5.85, 12.3, 1.0,
        [[("The rest of this talk walks through Layer 1 first \u2014 how a single comparison is scored, and how it's "
           "proposed to get sharper \u2014 then Layer 2: how many of those comparisons combine into a trustworthy "
           "district ranking across three different aggregation methods.", {"size": 12.5, "color": BODY_L})]],
        line_spacing=1.3)
page_no(s, 2, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 3 — Climate-Analog Similarity: Inputs & Pipeline
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "Climate-Analog Similarity Scoring", "tools/era5/climate_similarity.py \u00b7 threshold-matched feature count \u00b7 part 1 of 2")
note_box(s, 0.5, 1.4, 12.33, 0.62, [[
    ("This is what runs today. ", {"size": 11.5, "bold": True, "color": RGBColor(0x33,0x33,0x33)}),
    ("Every candidate location is scored against one source by counting how many climate features fall within a "
     "crop-specific tolerance of it \u2014 a plain match count, no weighting or distance metric.", {"size": 11.5, "color": BODY})
]], line_spacing=1.25)

section_h2(s, 0.5, 2.2, 12.33, "Inputs")
table(s, 0.5, 2.58, 12.33, 1.35,
      ["Symbol", "Meaning", "Comes from"],
      [
          ["source", "the (district, year, offset) row being queried", "--district --year --source-offset"],
          ["candidate", "one other (district, year, offset) row from the pool", "every row in --years \u00d7 --target-offsets"],
          ["F", "set of scored feature columns", "config.similarity_thresholds keys, e.g. s5_heat_stress_days"],
          ["tol(c)", "tolerance for feature c", "config.similarity_thresholds[c], crop-specific JSON"],
      ], col_w=[0.16, 0.44, 0.4])

section_h2(s, 0.5, 4.15, 12.33, "Scoring pipeline")
pipeline(s, 0.5, 4.55, 12.33, [
    ("\U0001F4CD", "Source + Candidate", "2 stage-feature rows"),
    ("\u2796", "diff(c) per feature", "|source \u2212 candidate|"),
    ("\U0001F6A6", "Threshold check", "diff(c) \u2264 tol(c) ?"),
    ("\u2795", "Sum matches", "matched, compared"),
    ("\U0001F3C6", "Rank top-N", "by (matched, compared)"),
], box_h=0.85)

section_h2(s, 0.5, 5.65, 6.0, "1. Per-feature match", size=13)
formula_box(s, 0.5, 6.0, 6.0, 0.75,
            ["diff(c)  = | source[c] \u2212 candidate[c] |", "match(c) = 1  if diff(c) \u2264 tol(c)  else 0"])
textbox(s, 0.5, 6.82, 6.0, 0.5, [[("If either value is null, c is skipped entirely \u2014 counts toward neither matched nor compared.",
       {"size": 10, "color": SUBTLE})]], line_spacing=1.2)

section_h2(s, 6.85, 5.65, 5.98, "How \u201ctolerance\u201d works", size=13)
step_diagram(s, 6.85, 5.95, w=5.9, h=1.15)
page_no(s, 3, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 4 — Climate-Analog Similarity: Scoring & Output
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "Climate-Analog Similarity Scoring", "part 2 of 2 \u2014 turning per-feature matches into a ranked list")

LX, RX, CW = 0.5, 6.75, 6.05
section_h2(s, LX, 1.55, CW, "2. Aggregate score")
formula_box(s, LX, 1.92, CW, 0.85,
            ["compared = \u03a3 c\u2208F  [ source[c] and candidate[c] both present ]",
             "matched   = \u03a3 c\u2208F  match(c)"])
textbox(s, LX, 2.86, CW, 0.6,
        [[("matched is the similarity score itself \u2014 a plain count, out of a possible compared (\u2264|F|). "
           "No weighting, no averaging, no distance metric.", {"size": 11, "color": SUBTLE})]], line_spacing=1.25)

section_h2(s, LX, 3.6, CW, "3. Candidate pool & exclusion")
formula_box(s, LX, 3.97, CW, 1.05,
            ["pool = { (d, y, o) : o \u2208 target_offsets,", "         y \u2208 years, d \u2208 all districts }",
             "        \u2212 { (district, year, source_offset) }"])
textbox(s, LX, 5.1, CW, 0.75,
        [[("Only the exact source triple is removed. The same district at a different offset legitimately stays in "
           "the pool, tagged with its offset.", {"size": 11, "color": SUBTLE})]], line_spacing=1.25)

section_h2(s, RX, 1.55, CW, "4. Ranking")
formula_box(s, RX, 1.92, CW, 0.75,
            ["sort(pool, key = (matched, compared), order = descending)", "result = top_n"])

section_h2(s, RX, 2.95, CW, "5. Output row schema")
table(s, RX, 3.32, CW, 1.55,
      ["Column", "Value"],
      [
          ["district, year, offset", "identifies the candidate"],
          ["matched", "the score \u2014 count of features that matched"],
          ["compared", "count of features where both values existed (\u2264|F|)"],
          ["matched_features", "semicolon-joined names of the matched columns"],
      ], col_w=[0.32, 0.68])
note_box(s, RX, 5.15, CW, 0.6,
         [[("Written as a CSV named after the source:", {"size": 10.5, "color": BODY})],
          [("era5/similarity/{district}_{year}_on{source_offset}.csv", {"size": 10, "font": MONO, "color": RGBColor(0x33,0x33,0x33)})]],
         line_spacing=1.2)
page_no(s, 4, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 5 — Worked real example
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "A Real Example: Karimnagar \u2192 Warangal, 2025", "Live output from climate_similarity.py \u2014 not illustrative, this is an actual run")

LX, RX, CW = 0.5, 6.75, 6.05
section_h2(s, LX, 1.55, CW, "The comparison")
textbox(s, LX, 1.95, CW, 0.55,
        [[("Using Karimnagar 2025 as the source, every other district in the pool gets scored. The top match: ",
           {"size": 12}), ("Warangal, 2025.", {"size": 12, "bold": True, "color": DARK})]], line_spacing=1.25)
progress_bar(s, LX, 2.65, 4.3, 71, "25 / 35")
textbox(s, LX, 2.95, CW, 0.55,
        [[("25 of 35 climate features matched within tolerance \u2014 the other 10 (mostly rainfall/soil-moisture at a "
           "few stages) fell outside it.", {"size": 11, "color": SUBTLE})]], line_spacing=1.25)

section_h2(s, LX, 3.75, CW, "Runners-up (same source)")
table(s, LX, 4.12, CW, 1.5,
      ["District", "Matched"],
      [
          ["Khammam", "24 / 35"],
          ["Karimnagar (offset+1)", "22 / 35"],
          ["Banswara", "21 / 35"],
          ["Adilabad", "21 / 35"],
      ], col_w=[0.65, 0.35])

section_h2(s, RX, 1.55, CW, "Which features actually matched")
textbox(s, RX, 1.95, CW, 0.35,
        [[("Grouped by growth stage \u2014 what specifically lined up:", {"size": 11, "color": SUBTLE})]])
stage_data = [
    ("s1 Establishment", "rainfall_mm \u00b7 temp_mean_C \u00b7 water_balance_mm"),
    ("s2 Tillering", "GDD \u00b7 soil_moisture \u00b7 water_balance_mm"),
    ("s3 Panicle Init.", "rainfall_mm \u00b7 solar_MJ \u00b7 temp_mean_C \u00b7 water_balance_mm"),
    ("s4 Booting", "rainfall_mm \u00b7 temp_mean_C"),
    ("s5 Flowering \u2605", "heat_stress_days \u00b7 relative_humidity \u00b7 temp_mean_C"),
    ("s6 Grain Filling", "GDD \u00b7 rainfall_mm \u00b7 solar_MJ \u00b7 temp_mean_C \u00b7 water_balance_mm"),
    ("s7 Maturity + Season", "temp_mean_C \u00b7 season_solar_MJ \u00b7 season_heat_stress_days \u00b7 season_water_balance_mm \u00b7 season_GDD_total"),
]
sy = 2.35
for lab, feats in stage_data:
    textbox(s, RX, sy, CW, 0.2, [[(lab, {"size": 9, "bold": True, "color": SUBTLE})]])
    box = textbox(s, RX, sy + 0.19, CW, 0.32, [[(feats, {"size": 9.5, "font": MONO, "color": BLUE_TAG_TX})]], line_spacing=1.1)
    sy += 0.55
page_no(s, 5, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 6 — Proposed weighted & normalized matching
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "Scoring Extension (Proposed) \u2014 Weighted & Normalized Matching",
            "Not implemented yet \u00b7 generalizes the current match-count score, doesn't replace it",
            title_size=22)
note_box(s, 0.5, 1.42, 12.33, 0.68, [[
    ("Problem with a raw count: ", {"size": 11, "bold": True, "color": RGBColor(0x33,0x33,0x33)}),
    ("every matched feature is worth exactly 1 point, so flowering (agronomically critical) counts the same as a "
     "minor maturity-stage match. A raw count is also not comparable across configs with different numbers of "
     "thresholds.", {"size": 11, "color": BODY})
]], line_spacing=1.22)

LX, RX, CW = 0.5, 6.75, 6.05
section_h2(s, LX, 2.3, CW, "1. Per-feature weight")
formula_box(s, LX, 2.67, CW, 0.85,
            ['"similarity_weights": {', '  "s5_heat_stress_days": 2.0,  "s1_rainfall_mm": 1.0, ...', '}'], mono_size=10.5)
textbox(s, LX, 3.6, CW, 0.55,
        [[("Default weight = 1 \u2192 collapses to today's plain count when unconfigured. Natural default: weight every "
           "feature in a critical stage (Flowering) higher.", {"size": 10.5, "color": SUBTLE})]], line_spacing=1.2)
weight_bars(s, LX + 0.3, 4.2, w=5.4, h=1.55)
textbox(s, LX, 5.85, CW, 0.3, [[("Illustrative default \u2014 s5 = Flowering (is_critical: true), weighted 2\u00d7",
        {"size": 9.5, "color": SUBTLE, "italic": True})]], align=PP_ALIGN.CENTER)

section_h2(s, RX, 2.3, CW, "2. Weighted aggregate \u2192 normalized score")
formula_box(s, RX, 2.67, CW, 1.0,
            ["w_matched  = \u03a3 weight(c)\u00b7match(c)", "w_compared = \u03a3 weight(c)\u00b7[both present]",
             "score = w_matched / w_compared  \u2208 [0,1]"])
section_h2(s, RX, 3.85, CW, "Relationship to current scoring")
table(s, RX, 4.22, CW, 0.95,
      ["All weights = 1", "Result"],
      [
          ["Ranking by w_matched", "identical order to today's matched"],
          ["Ranking by score", "re-ranks by match rate instead of raw count"],
      ], col_w=[0.34, 0.66])
note_box(s, RX, 5.3, CW, 0.65,
         [[("Open question before implementing: rank by w_matched (favors breadth) or score (favors match rate)? "
            "These can disagree.", {"size": 10.5, "color": BODY})]], line_spacing=1.2)
page_no(s, 6, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 7 — District-to-district: overview & three methods
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "District-to-District Suitability Scoring", "tools/era5/district_suitability.py \u00b7 three selectable methodologies \u00b7 part 1 of 2")
note_box(s, 0.5, 1.42, 12.33, 0.72, [[
    ("The per-feature scoring on the previous slides compares ", {"size": 11, "color": BODY}),
    ("one", {"size": 11, "bold": True, "color": RGBColor(0x33,0x33,0x33)}),
    (" source vector to ", {"size": 11, "color": BODY}),
    ("one", {"size": 11, "bold": True, "color": RGBColor(0x33,0x33,0x33)}),
    (" target vector. This is one level up: comparing a whole window of the source's climate history against a "
     "whole window of the target's recent climate, instead of trusting a single noisy year-to-year comparison.",
     {"size": 11, "color": BODY})
]], line_spacing=1.22)

pipeline(s, 0.5, 2.28, 12.33, [
    ("\U0001F4CD", "Source district", "+ reference year"),
    ("\U0001F4C5", "Source window", "\u226415 vectors"),
    ("\u2715", "Target window", "\u226415 vectors"),
    ("\U0001F6A6", "225 pairwise scores", "per-feature threshold match"),
    ("\u03a3", "Aggregate score", "one of 3 methods"),
    ("\U0001F3C6", "Rank candidates", "by score"),
], box_h=0.8)

section_h2(s, 0.5, 3.4, 12.33, "The three methodologies we use")
textbox(s, 0.5, 3.78, 12.33, 0.5,
        [[("All three run on the exact same 225-cell source\u00d7target pairwise matrix \u2014 they differ only in how "
           "that matrix gets rolled up into one number. All are implemented and live-selectable in the dashboard.",
           {"size": 10.5, "color": SUBTLE})]], line_spacing=1.2)
table(s, 0.5, 4.34, 12.33, 2.55,
      ["Method", "Rule", "What it's built to catch"],
      [
          [("Count", {"bold": True, "color": BLUE_TAG_TX}), "matched_pairs / total_pairs \u00d7 100",
           "The default, simplest read: how many of the 225 combinations agreed, all weighted equally."],
          [("Target Coverage", {"bold": True, "color": OK_TX}), "covered_targets / total_targets \u00d7 100",
           "A candidate year with zero matches anywhere in the source's history \u2014 no precedent at all, which "
           "Count can bury under matches elsewhere."],
          [("Symmetric Coverage", {"bold": True, "color": WARN_TX}), "min(forward_pct, backward_pct)",
           "A candidate that's climatically narrow \u2014 fully covered forward, but only ever matches a sliver of "
           "the source's proven range."],
      ], col_w=[0.17, 0.28, 0.55], body_size=10.5)
page_no(s, 7, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 8 — District-to-district: formulas & parameters
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "District-to-District Suitability Scoring", "part 2 of 2 \u2014 window formulas, the Count method, and open ideas")

LX, RX, CW = 0.5, 6.75, 6.05
section_h2(s, LX, 1.55, CW, "1. Two windows, not two points")
formula_box(s, LX, 1.92, CW, 0.7,
            ["source_years = [ref_year \u2212 source_window \u2026 ref_year \u2212 1]", "target_years = most recent target_window years"], mono_size=10.5)
textbox(s, LX, 2.65, CW, 0.55,
        [[("Source = the climate the crop is already proven under. Target = the candidate district's climate "
           "now (latest years actually downloaded).", {"size": 10, "color": SUBTLE})]], line_spacing=1.2)

section_h2(s, LX, 3.35, CW, "2. Every source vector \u00d7 every target vector")
formula_box(s, LX, 3.72, CW, 0.7,
            ["pair_score(s,t) = 100 \u00b7 matched(s,t) / compared(s,t)", "is_match(s,t) = pair_score(s,t) \u2265 threshold"], mono_size=10.5)
textbox(s, LX, 4.45, CW, 0.4,
        [[("Up to 15\u00d715 = 225 pairs. Pairs with compared=0 are dropped, not counted as a miss.",
           {"size": 10, "color": SUBTLE})]], line_spacing=1.2)

section_h2(s, LX, 4.95, CW, "3. Count, in full")
formula_box(s, LX, 5.32, CW, 0.5, ["score = matched_pairs / total_pairs \u00d7 100"], mono_size=11, accent=BLUE, bg=BLUE_BG)
textbox(s, LX, 5.9, CW, 0.55,
        [[("The default: every one of the 225 combinations counts as equally-weighted evidence \u2014 no extra "
           "parameters beyond the threshold itself.", {"size": 10, "color": SUBTLE})]], line_spacing=1.2)

section_h2(s, RX, 1.55, CW, "Ideas not yet implemented")
table(s, RX, 1.92, CW, 1.4,
      ["Method", "How it would differ"],
      [
          ["Average per-target-vector rate", "Average each target vector's own match-rate against all sources \u2014 softer than existential coverage."],
          ["Recency-weighted average", "Weight each target year by recency \u2014 needs a decay function, not yet designed."],
      ], col_w=[0.34, 0.66], body_size=10)

section_h2(s, RX, 3.55, CW, "Tunable parameters")
textbox(s, RX, 3.92, CW, 0.6,
        [[("source_window, target_window, and threshold are all exposed live in the tuning dashboard "
           "(web_service/districtScoring) \u2014 run the ranking, inspect the click-through heatmap, and adjust.",
           {"size": 11, "color": BODY})]], line_spacing=1.25)
note_box(s, RX, 4.7, CW, 0.85,
         [[("Whichever method is used, ranking candidates by the resulting score answers the real question: not "
            "\u201cis Y suitable\u201d in isolation, but \u201cwhich Y is most suitable for what X already grows.\u201d",
            {"size": 10.5, "color": BODY})]], line_spacing=1.25)
page_no(s, 8, TOTAL_SLIDES)

# ── heatmap datasets (rgb, checked) ────────────────────────────────────────
TC_MATRIX = [
    [((55,92,139),1), ((167,192,222),0), ((176,200,229),0), ((48,85,133),1), ((182,205,234),0), ((170,195,225),0)],
    [((176,200,229),0), ((61,97,143),1), ((170,195,225),0), ((163,188,219),0), ((176,200,229),0), ((167,192,222),0)],
    [((182,205,234),0), ((170,195,225),0), ((163,188,219),0), ((176,200,229),0), ((170,195,225),0), ((182,205,234),0)],
    [((167,192,222),0), ((176,200,229),0), ((51,88,136),1), ((170,195,225),0), ((163,188,219),0), ((176,200,229),0)],
    [((170,195,225),0), ((163,188,219),0), ((176,200,229),0), ((167,192,222),0), ((157,183,215),0), ((170,195,225),0)],
    [((176,200,229),0), ((170,195,225),0), ((167,192,222),0), ((176,200,229),0), ((170,195,225),0), ((163,188,219),0)],
]
TC_COLS = [("t1",1),("t2",1),("t3",1),("t4",1),("t5",0),("t6",0)]
TC_ROWS = [("s1",None),("s2",None),("s3",None),("s4",None),("s5",None),("s6",None)]

SC_MATRIX = [
    [((163,188,219),0), ((176,200,229),0), ((147,174,208),0), ((170,195,225),0), ((157,183,215),0), ((182,205,234),0)],
    [((55,92,139),1), ((48,85,133),1), ((61,97,143),1), ((138,166,201),0), ((167,192,222),0), ((170,195,225),0)],
    [((176,200,229),0), ((170,195,225),0), ((163,188,219),0), ((51,88,136),1), ((59,95,142),1), ((42,80,129),1)],
    [((147,174,208),0), ((157,183,215),0), ((170,195,225),0), ((163,188,219),0), ((176,200,229),0), ((151,178,211),0)],
    [((182,205,234),0), ((167,192,222),0), ((176,200,229),0), ((170,195,225),0), ((163,188,219),0), ((157,183,215),0)],
    [((157,183,215),0), ((170,195,225),0), ((163,188,219),0), ((176,200,229),0), ((167,192,222),0), ((182,205,234),0)],
]
SC_COLS = [("t1",1),("t2",1),("t3",1),("t4",1),("t5",1),("t6",1)]
SC_ROWS = [("s1",0),("s2",1),("s3",1),("s4",0),("s5",0),("s6",0)]

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 9 — Target Coverage
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "District Scoring \u2014 Target Coverage Method", "score_from_matrix_coverage() \u00b7 selectable in the dashboard")
note_box(s, 0.5, 1.4, 12.33, 0.85, [[
    ("Existential, not averaged: ", {"size": 11, "bold": True, "color": RGBColor(0x33,0x33,0x33)}),
    ("a target vector counts as covered if at least one source vector matches it. A target vector with zero "
     "matches has no historical precedent anywhere in the source's proven climate \u2014 a real risk signal a plain "
     "pair-count can bury.", {"size": 11, "color": BODY})
]], line_spacing=1.22)

LX, RX, CW = 0.5, 6.9, 5.9
section_h2(s, LX, 2.35, CW, "Formula")
formula_box(s, LX, 2.72, CW, 0.95,
            ["covered(t) = \u2203 s : is_match(s, t)", "coverage_pct = 100 \u00b7 |{t: covered(t)}| / |target_vectors|",
             "fully_covered = coverage_pct = 100"], mono_size=10.5)
section_h2(s, LX, 3.77, CW, "Worked example \u2014 6 source \u00d7 6 target vectors")
textbox(s, LX, 4.11, CW, 0.22, [[("Illustrative, not live data. Threshold = 70%.", {"size": 9.5, "color": SUBTLE})]])
hm_x, hm_y = LX + 0.55, 4.36
tw, th = heatmap(s, hm_x, hm_y, TC_MATRIX, TC_COLS, TC_ROWS, cell=0.32, gap=0.035, rowlabel_w=0.42, header_h=0.26)
heatmap_legend(s, hm_x, hm_y + th + 0.08, w=1.15)

section_h2(s, RX, 2.4, CW, "Reading the example")
textbox(s, RX, 2.77, CW, 0.75,
        [[("4 matched pairs each land in a different column (s1\u2192t1, s1\u2192t4, s2\u2192t2, s4\u2192t3) \u2014 so 4 of 6 target "
           "vectors are covered, 2 (t5, t6) have no historical precedent at all.", {"size": 11, "color": BODY})]], line_spacing=1.25)
formula_box(s, RX, 3.55, CW, 0.6, ["coverage_pct = 100 \u00b7 4/6 = 66.67%", "fully_covered = false"], mono_size=11, accent=BLUE, bg=BLUE_BG)

section_h2(s, RX, 4.3, CW, "What this catches that Count doesn't")
textbox(s, RX, 4.67, CW, 0.65,
        [[("A plain match count would report \u201c4 matched pairs\u201d without ever surfacing that t5 and t6 matched "
           "nothing in the source's history. Target Coverage makes that gap the headline, not a footnote.",
           {"size": 10.5, "color": BODY})]], line_spacing=1.22)
table(s, RX, 5.4, CW, 0.95,
      ["Column", "Meaning"],
      [
          ["coverage_pct", "the ranking/sort key for this method"],
          ["fully_covered", "\u2713 only when every target vector is covered"],
      ], col_w=[0.32, 0.68], body_size=10)
page_no(s, 9, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
# SLIDE 10 — Symmetric Coverage
# ══════════════════════════════════════════════════════════════════════════
s = slide()
title_block(s, "District Scoring \u2014 Symmetric Coverage Method", "score_from_matrix_symmetric() \u00b7 selectable in the dashboard")
note_box(s, 0.5, 1.4, 12.33, 0.95, [[
    ("Target Coverage checked in both directions. ", {"size": 11, "bold": True, "color": RGBColor(0x33,0x33,0x33)}),
    ("Forward = does every target vector have \u22651 matching source? Backward = does every source vector have "
     "\u22651 matching target? A climatically-narrow target can satisfy forward coverage while only ever matching a "
     "sliver of the source's range \u2014 backward coverage catches that.", {"size": 11, "color": BODY})
]], line_spacing=1.2)

LX, RX, CW = 0.5, 6.9, 5.9
section_h2(s, LX, 2.45, CW, "Formula")
formula_box(s, LX, 2.82, CW, 0.95,
            ["forward_pct = 100\u00b7|{t:\u2203s,match}| / |target_vectors|", "backward_pct = 100\u00b7|{s:\u2203t,match}| / |source_vectors|",
             "combined_pct = min(forward_pct, backward_pct)"], mono_size=10)
section_h2(s, LX, 3.87, CW, "Worked example \u2014 same style, viewed both ways")
hm_x, hm_y = LX + 0.55, 4.24
tw, th = heatmap(s, hm_x, hm_y, SC_MATRIX, SC_COLS, SC_ROWS, cell=0.32, gap=0.035, rowlabel_w=0.42, header_h=0.26)
heatmap_legend(s, hm_x, hm_y + th + 0.08, w=1.15)

section_h2(s, RX, 2.45, CW, "Reading the example")
textbox(s, RX, 2.82, CW, 0.85,
        [[("Every target vector matches something \u2014 forward coverage looks perfect. But only 2 of the source's 6 "
           "vectors (s2, s3) were ever the reason for a match; s1, s4, s5, s6 never show up in the target at all.",
           {"size": 10.5, "color": BODY})]], line_spacing=1.22)
formula_box(s, RX, 3.7, CW, 0.85,
            ["forward_pct = 100\u00b76/6 = 100%   backward_pct = 100\u00b72/6 = 33.3%", "combined_pct = min(100, 33.3) = 33.3%   fully_covered = false"],
            mono_size=10, accent=BLUE, bg=BLUE_BG)

section_h2(s, RX, 4.7, CW, "What this catches, vs. Target Coverage")
textbox(s, RX, 5.07, CW, 0.9,
        [[("Under Target Coverage alone, this exact matrix would score a clean 100%, fully_covered = true. "
           "Symmetric Coverage reveals that rested on just 2 of the source's 6 proven years \u2014 same data, very "
           "different verdict.", {"size": 10.5, "color": BODY})]], line_spacing=1.2)
page_no(s, 10, TOTAL_SLIDES)

# ══════════════════════════════════════════════════════════════════════════
out_path = "/home/shreshth/agri-doc-v2/agri-doc-parser/docs/ashish-meeting.pptx"
prs.save(out_path)
print("Saved:", out_path, "-", len(prs.slides.__iter__.__self__._sldIdLst), "slides")
