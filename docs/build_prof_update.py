"""
Build docs/prof_update_soil_similarity.html — a 3-page progress update on
soil similarity scoring (prev/next pages, prints one page per sheet).

The diagram kit (pastel cards, icons, arrows) is copied from
rule_engine_explainer.html so both documents look alike, and the screenshots
in figures/prof_update/ are embedded so the HTML is a single file that can be
mailed as is.

Screenshots come from the soil similarity explorer (web_service/soilSimilarity,
port 8007): Karnal as source ranked by cosine, and the Karnal -> Kota
comparison panel with soft cosine selected.

Run:  python docs/build_prof_update.py
"""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.soilgrids.soil_similarity import combine  # noqa: E402

DOCS = Path(__file__).parent
FIGS = DOCS / "figures" / "prof_update"
OUT = DOCS / "prof_update_soil_similarity.html"


def diagram_kit() -> str:
    src = (DOCS / "rule_engine_explainer.html").read_text(encoding="utf-8")
    start = src.index("const C = {")
    end = src.index("// ── Figures")
    return src[start:end]


def img(name: str) -> str:
    data = base64.b64encode((FIGS / name).read_bytes()).decode()
    return f"data:image/jpeg;base64,{data}"


HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Soil Similarity Update</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', system-ui, sans-serif; background: #fff; color: #111; display: flex; height: 100vh; overflow: hidden; }

  #sidebar { width: 56px; min-width: 56px; background: #f5f5f5; border-right: 1px solid #ddd;
    display: flex; flex-direction: column; align-items: center; padding-top: 20px; gap: 8px; }
  .nav-btn { width: 36px; height: 36px; border-radius: 50%; border: 1px solid #ccc; background: #fff; color: #555;
    font-size: 12px; font-weight: 600; cursor: pointer; display: flex; align-items: center; justify-content: center; }
  .nav-btn:hover, .nav-btn.active { background: #111; color: #fff; border-color: #111; }

  #main { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
  #slide-area { flex: 1; overflow-y: auto; padding: 36px 64px; }
  #bottom-bar { padding: 12px 64px; border-top: 1px solid #e5e5e5; display: flex; justify-content: space-between; align-items: center; background: #fafafa; }
  .arrow-btn { background: none; border: 1px solid #ccc; color: #333; padding: 6px 18px; border-radius: 4px; cursor: pointer; font-size: 13px; font-weight: 500; }
  .arrow-btn:hover { background: #111; color: #fff; border-color: #111; }
  .arrow-btn:disabled { opacity: 0.25; cursor: default; }
  #counter { font-size: 12px; color: #999; }

  .slide { display: none; max-width: 1080px; margin: 0 auto; }
  .slide.active { display: block; animation: fadeIn 0.18s ease; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(5px); } to { opacity: 1; transform: none; } }

  .meta { font-size: 12px; color: #8a96a6; margin-bottom: 10px; letter-spacing: .3px; }
  h2 { font-size: 15px; font-weight: 700; color: #1e3a5f; margin: 22px 0 10px; border-bottom: 1px solid #e5e5e5; padding-bottom: 6px; }
  p { font-size: 14px; color: #444; line-height: 1.7; margin-bottom: 10px; }
  ul { padding-left: 20px; margin: 6px 0 12px; }
  li { font-size: 14.5px; color: #333; margin-bottom: 8px; line-height: 1.6; }
  li strong { color: #111; }

  .shot { display: block; width: 100%; border: 1px solid #d5dbe3; border-radius: 10px; box-shadow: 0 2px 10px rgba(30, 58, 95, .12); }
  .cap { font-size: 12px; color: #777; margin: 8px 0 4px; line-height: 1.6; }

  .grid { display: grid; gap: 22px; }
  .grid.col2 { grid-template-columns: 1fr 1fr; }
  @media (max-width: 900px) { .grid.col2 { grid-template-columns: 1fr; } #slide-area { padding: 24px 16px; } }

  .formula { background: #f4f8fe; border: 1px solid #cfe0f6; border-radius: 8px; padding: 12px 16px; margin: 8px 0; font-size: 15px; line-height: 2; color: #1f2d3d; }
  .formula .lbl { display: inline-block; min-width: 108px; font-weight: 700; color: #1e3a5f; }
  .formula .w { color: #5b6b7f; font-size: 13px; }

  table { width: 100%; border-collapse: collapse; font-size: 13.5px; margin: 8px 0; }
  th { background: #f5f6f8; padding: 7px 10px; text-align: left; font-size: 11px; text-transform: uppercase; letter-spacing: .6px; color: #5b6b7f; border-bottom: 1px solid #dde2e8; }
  td { padding: 7px 10px; border-bottom: 1px solid #eef0f3; color: #333; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
  tr.hl td { background: #fff8e6; }

  .status { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 6px; }
  .st { border: 1px solid #dde2e8; border-radius: 10px; padding: 12px 16px; }
  .st.done { background: #eef8f1; border-color: #a8d8b9; }
  .st.wip { background: #fff8e6; border-color: #f0d28a; }
  .st b { display: block; font-size: 12px; letter-spacing: .6px; text-transform: uppercase; margin-bottom: 6px; color: #1e3a5f; }
  .st li { font-size: 13.5px; margin-bottom: 4px; }

  /* Diagrams (kit copied from rule_engine_explainer.html) */
  figure.dg { margin: 0 0 14px; }
  figure.dg svg { display: block; width: 100%; height: auto; }
  figure.dg svg text { font-family: 'Segoe UI', system-ui, sans-serif; }
  figure.dg svg text.dg-m { font-family: 'Cascadia Code', 'Fira Code', 'Consolas', monospace; }
  .dg-card { filter: drop-shadow(0 1px 1.5px rgba(30, 58, 95, .10)); }

  @media print {
    body { display: block; height: auto; overflow: visible; }
    #sidebar, #bottom-bar { display: none; }
    #slide-area { overflow: visible; padding: 0; }
    .slide { display: block !important; page-break-after: always; animation: none; }
    .shot { box-shadow: none; }
  }
</style>
</head>
<body>
<div id="sidebar"></div>
<div id="main">
  <div id="slide-area">

<!-- ── 1. The explorer ─────────────────────────────────────────────────── -->
<section class="slide" data-title="Soil similarity explorer">
  <div class="meta">VARTA-Seeds · progress update · 21 October 2026</div>
  <div id="fig-title1"></div>
  <img class="shot" src="__SHOT_RANKING__" alt="Soil similarity explorer with Karnal as the source district">
  <p class="cap">Source: Karnal, Haryana. Left: every other district ranked by soil similarity. Right: districts coloured by similarity to Karnal (gold), light = similar.</p>
  <ul>
    <li><strong>Pick any of the 731 Survey of India districts</strong> and every other district is ranked by how alike its soil is.</li>
    <li><strong>Karnal's closest matches</strong> are Kaithal, Jalaun, Ludhiana and Panipat: the alluvial plains of Haryana, Punjab and western Uttar Pradesh.</li>
    <li><strong>Two measures side by side</strong>, cosine and soft cosine (next page). Clicking a district shows both districts' soil make-up next to each other.</li>
  </ul>
</section>

<!-- ── 2. Soil vector and score ────────────────────────────────────────── -->
<section class="slide" data-title="Soil vector and cosine score">
  <div id="fig-vector"></div>
  <div class="formula">
    <span class="lbl">Soil vector</span> p = (p<sub>0</sub>, …, p<sub>24</sub>), &nbsp; p<sub>k</sub> = share of the district's pixels in cluster k &nbsp;<span class="w">(sums to 1)</span><br>
    <span class="lbl">Cosine</span> cos(p, q) = p·q / (‖p‖ ‖q‖) &nbsp;<span class="w">— different clusters count as unrelated</span><br>
    <span class="lbl">Soft cosine</span> pᵀSq / √(pᵀSp · qᵀSq), &nbsp; S<sub>ij</sub> = exp(−d<sub>ij</sub>² / 2σ²) &nbsp;<span class="w">— d<sub>ij</sub> = distance between cluster centres, σ = 2.04</span>
  </div>
  <div class="grid col2" style="margin-top:14px">
    <div>
      <h2 style="margin-top:0">Karnal against four districts</h2>
      <table>
        <tr><th>Target</th><th>Main clusters</th><th class="num">Cosine</th><th class="num">Soft</th></tr>
        <tr><td>Kaithal, Haryana</td><td>c21 92%, c8 7%</td><td class="num">100.0%</td><td class="num">100.0%</td></tr>
        <tr><td>Meerut, Uttar Pradesh</td><td>c21 67%, c8 33%</td><td class="num">92.6%</td><td class="num">97.1%</td></tr>
        <tr class="hl"><td>Kota, Rajasthan</td><td>c13 61%, c3 25%</td><td class="num">2.1%</td><td class="num">72.6%</td></tr>
        <tr><td>Jaisalmer, Rajasthan</td><td>c10 98% (desert)</td><td class="num">0.0%</td><td class="num">12.5%</td></tr>
      </table>
      <p style="font-size:13px;margin-top:8px">Karnal is c21 94%, c8 6%. Kota shares almost no clusters with it, so cosine is near 0. But Kota's main cluster c13 sits next to c21 in soil properties (pH 7.3 vs 7.7, clay 26% vs 24%), so soft cosine gives it partial credit. Jaisalmer's desert soil stays far away under both.</p>
    </div>
    <div>
      <img class="shot" style="max-width:420px" src="__SHOT_COMPARE__" alt="Karnal compared with Kota in the soil similarity explorer">
      <p class="cap">Karnal → Kota in the explorer: each cluster's share in the two districts, with its clay, sand, pH, SOC and CEC.</p>
    </div>
  </div>
</section>

<!-- ── 3. Combined with climate ────────────────────────────────────────── -->
<section class="slide" data-title="Soil + climate → combined score">
  <div id="fig-combine"></div>
  <div class="formula">
    <span class="lbl">Combined %</span> exp( [ w<sub>1</sub>·ln(1 + Climate%) + w<sub>2</sub>·ln(1 + Soil%) ] / (w<sub>1</sub> + w<sub>2</sub>) ) − 1 &nbsp;<span class="w">— weighted geometric mean, 0 to 100, weights set in the page (default 1 : 1)</span>
  </div>
  <div class="grid col2" style="margin-top:14px">
    <div>
      <h2 style="margin-top:0">How the formula behaves (w<sub>1</sub> = w<sub>2</sub> = 1)</h2>
      <table>
        <tr><th class="num">Climate %</th><th class="num">Soil %</th><th class="num">Combined %</th></tr>
__COMBINE_ROWS__
      </table>
      <p style="font-size:13px;margin-top:8px">The result lies between the two scores, pulled towards the weaker one, so a district needs both a good climate and a good soil match to rank high. With w<sub>2</sub> = 0 it is exactly the climate score.</p>
    </div>
    <div>
      <h2 style="margin-top:0">Where it stands</h2>
      <div class="status" style="grid-template-columns:1fr">
        <div class="st done"><b>Done</b><ul>
          <li>Soil clusters for paddy on the Survey of India districts (K = 25)</li>
          <li>Soil score for every district pair, cosine and soft cosine</li>
          <li>Scoring table: Climate % · Soil % · Combined % · Rules</li>
          <li>Soil similarity explorer (page 1)</li>
        </ul></div>
        <div class="st wip"><b>In progress</b><ul>
          <li>Weekly ERA5 climate on the same Survey of India districts (2013–2025, Earth Engine)</li>
          <li>Then: rebuild the climate stage vectors and switch them in. Soil % and Combined % fill in from that point</li>
        </ul></div>
      </div>
    </div>
  </div>
</section>

  </div>
  <div id="bottom-bar">
    <button class="arrow-btn" id="prev" onclick="navigate(-1)">&larr; Prev</button>
    <span id="counter"></span>
    <button class="arrow-btn" id="next" onclick="navigate(1)">Next &rarr;</button>
  </div>
</div>

<script>
// ── Diagram kit (from rule_engine_explainer.html) ───────────────────────────
__KIT__
// ── Figures ─────────────────────────────────────────────────────────────────
function banner(title, sub) { return fig(1080, 0, '', title, { title, sub }); }

function figVector() {
  const W = 240, H = 176, gap = (1080 - 4 * W) / 3, y = 0;
  const xs = [0, 1, 2, 3].map(i => i * (W + gap));
  let s = '';
  s += card({ x: xs[0], y, w: W, h: H, c: 'amber', lay: 'v', icon: 'globe', title: 'SoilGrids pixels', sub: ['250 m across India', '20 paddy soil features'] });
  s += card({ x: xs[1], y, w: W, h: H, c: 'purple', lay: 'v', icon: 'nodes', title: 'K-means, K = 25', sub: ['50 M pixels', 'each pixel → one cluster'] });
  s += card({ x: xs[2], y, w: W, h: H, c: 'blue', lay: 'v', icon: 'bars', title: 'District soil vector', sub: ['share of pixels per cluster', 'Karnal: c21 94%, c8 6%'] });
  s += card({ x: xs[3], y, w: W, h: H, c: 'green', lay: 'v', icon: 'scale', title: 'Similarity score', sub: ['cosine / soft cosine', 'source vs every district'], strong: true });
  for (let i = 0; i < 3; i++) s += arrow([[xs[i] + W + 6, H / 2], [xs[i + 1] - 6, H / 2]]);
  return fig(1080, H, s, 'Soil vector pipeline', { title: 'Soil vector and similarity score', sub: 'From soil pixels to one 25-long vector per district' });
}

function figCombine() {
  const W = 250, H = 84;
  let s = '';
  s += card({ x: 0, y: 0, w: W, h: H, c: 'amber', icon: 'sun', title: 'Climate %', sub: ['stage-vector match (ERA5)'] });
  s += card({ x: 0, y: 112, w: W, h: H, c: 'blue', icon: 'bars', title: 'Soil %', sub: ['cosine / soft cosine'] });
  s += card({ x: 415, y: 46, w: W, h: 104, c: 'green', icon: 'sigma', title: 'Combined %', sub: ['weighted log mean', 'w₁ climate, w₂ soil'], strong: true });
  s += card({ x: 830, y: 46, w: W, h: 104, c: 'purple', icon: 'checklist', title: 'Ranked districts', sub: ['sorted by Combined %', 'rules shown alongside'] });
  s += curve(W + 6, H / 2, 409, 80) + curve(W + 6, 112 + H / 2, 409, 116);
  s += arrow([[665 + 6, 98], [830 - 6, 98]]);
  return fig(1080, 196, s, 'Combining soil and climate', { title: 'Soil + climate → combined score', sub: 'How the district scoring page ranks on both' });
}

document.getElementById('fig-title1').innerHTML = banner('Soil similarity explorer', 'New web page: rank every district by how alike its soil is to a chosen district');
document.getElementById('fig-vector').innerHTML = figVector();
document.getElementById('fig-combine').innerHTML = figCombine();

// ── Pages ───────────────────────────────────────────────────────────────────
const slides = [...document.querySelectorAll('.slide')];
let cur = 0;
slides.forEach((s, i) => {
  s.id = 's-' + i;
  const b = document.createElement('button');
  b.className = 'nav-btn'; b.id = 'nb-' + i; b.textContent = i + 1; b.title = s.dataset.title;
  b.onclick = () => goTo(i);
  document.getElementById('sidebar').appendChild(b);
});
function goTo(i) {
  slides[cur].classList.remove('active'); document.getElementById('nb-' + cur).classList.remove('active');
  cur = i;
  slides[cur].classList.add('active'); document.getElementById('nb-' + cur).classList.add('active');
  document.getElementById('slide-area').scrollTop = 0;
  document.getElementById('counter').textContent = (cur + 1) + ' / ' + slides.length;
  document.getElementById('prev').disabled = cur === 0;
  document.getElementById('next').disabled = cur === slides.length - 1;
}
function navigate(d) { goTo(Math.max(0, Math.min(slides.length - 1, cur + d))); }
document.addEventListener('keydown', e => {
  if (e.key === 'ArrowRight' || e.key === 'ArrowDown') navigate(1);
  if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') navigate(-1);
});
goTo(0);
</script>
</body>
</html>
"""


def combine_rows() -> str:
    """Example rows for page 3, computed by the scoring code itself."""
    pairs = [(80, 90), (50, 50), (50, 38.1), (80, 10), (0, 100)]
    return "\n".join(f'        <tr><td class="num">{c:g}</td><td class="num">{s:g}</td>'
                     f'<td class="num">{combine(c, s):.1f}</td></tr>' for c, s in pairs)


def main():
    html = (HTML.replace("__KIT__", diagram_kit())
                .replace("__SHOT_RANKING__", img("soilsim_ranking.jpg"))
                .replace("__SHOT_COMPARE__", img("soilsim_compare_panel.jpg"))
                .replace("__COMBINE_ROWS__", combine_rows()))
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
