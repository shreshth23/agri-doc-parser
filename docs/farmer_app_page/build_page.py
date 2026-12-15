"""
Builds farmer_app_overview.html: a single self-contained page (screenshots embedded) about the farmer app.
Run after take_shots.py:  py docs/farmer_app_page/build_page.py
"""
import base64
import io
from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
SHOTS = HERE / "shots"


def img(name, width=1600):
    im = Image.open(SHOTS / name).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=84, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


STEPS = [
    ("01_start.png", "1 · Open on a map of India",
     "The farmer types a district name or zooms in and taps it. Nothing else is asked up front."),
    ("02_district.png", "2 · Varieties ranked for the district",
     "All 614 rice varieties we can place are ranked by how closely their home districts match the farmer's "
     "district in weather (last 5 years) and soil. Varieties already grown in the district come first. "
     "A small box then asks the first of five questions."),
    ("03_answers.png", "3 · One question at a time",
     "Each answer updates the list straight away. Here, after \"rainfed\" and \"low land\", 543 of 614 "
     "varieties carry at least one warning (it was 0 before the answers), each with a short reason such as "
     "\"Rain may end before harvest\" or \"Too short for deep water\". Any question can be skipped."),
    ("04_summary.png", "4 · \"Your field\" summary",
     "After the last question the box folds into a summary of the answers, with \"Change answers\"."),
    ("05_detail.png", "5 · Why a variety matches, and what to watch for",
     "Tapping a variety shows its match, weather and soil scores, and every check in plain words: Warning, "
     "No problem found, or Not checked. Each warning has its numbers and a \"Why this could be wrong\" note."),
    ("06_hindi.png", "6 · Hindi",
     "One button switches the whole page, including check names and explanations, to Hindi."),
]

QUESTIONS = [
    ("How long can the rice stay in your field?", "Hides varieties that take longer"),
    ("Rainfed or irrigated?", "Rainfed turns on \"Rain until harvest\" and \"Needs irrigation\""),
    ("How deep does water stand in the rains?", "Warns on short varieties for low land / deep water"),
    ("Transplant or sow directly?", "Direct sowing switches off the transplant-shock check"),
    ("When do you sow, against the monsoon?", "Picks which sowing date the weather checks read"),
]

css = """
:root { --ink:#1b2533; --body:#3b4250; --muted:#6b7380; --navy:#1f3a5f; --line:#d5dae1; --tint:#f3f5f8; --bg:#ffffff; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --ink:#e8ecf2; --body:#c9d0da; --muted:#9aa3b0; --navy:#9db7dc; --line:#3a4350; --tint:#1d232c; --bg:#12161c; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--body); font: 16px/1.6 Calibri, "Segoe UI", Arial, sans-serif; }
main { max-width: 1080px; margin: 0 auto; padding: 40px 16px 64px; }
h1 { font: 700 34px/1.2 Cambria, Georgia, serif; color: var(--ink); margin: 0 0 6px; }
h2 { font: 700 22px/1.3 Cambria, Georgia, serif; color: var(--ink); margin: 48px 0 12px; }
h3 { font-size: 18px; color: var(--ink); margin: 0 0 4px; }
.lead { font-size: 18px; color: var(--muted); margin: 0 0 28px; }
.stats { display:grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin: 0 0 8px; }
.stat { border:1px solid var(--line); padding: 14px 16px; }
.stat b { display:block; font: 700 28px Cambria, Georgia, serif; color: var(--navy); }
.stat span { font-size: 14px; color: var(--muted); }
figure { margin: 0 0 36px; }
figure img { width: 100%; height: auto; display:block; border:1px solid var(--line); }
figcaption { margin-top: 10px; }
figcaption p { margin: 0; }
.phone { display:grid; grid-template-columns: 300px 1fr; gap: 28px; align-items: start; }
.phone img { width: 100%; border:1px solid var(--line); }
@media (max-width: 680px) { .phone { grid-template-columns: 1fr; } .phone img { max-width: 300px; } }
table { border-collapse: collapse; width: 100%; font-size: 15px; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); vertical-align: top; }
th { color: var(--ink); background: var(--tint); }
ul { padding-left: 20px; } li { margin: 4px 0; }
code { background: var(--tint); padding: 1px 5px; font-size: 14px; }
.note { background: var(--tint); border: 1px solid var(--line); padding: 14px 16px; font-size: 15px; }
footer { margin-top: 48px; font-size: 13px; color: var(--muted); }
"""

parts = [f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rice Variety Advisor</title><style>{css}</style></head><body><main>
<h1>Rice Variety Advisor</h1>
<p class="lead">A simple page for a farmer: <i>"Which rice varieties suit my district?"</i> Pick a district,
answer up to five questions about the field, and get rice varieties ranked for it, each with plain warnings.</p>
<div class="stats">
  <div class="stat"><b>614</b><span>rice varieties ranked for any district</span></div>
  <div class="stat"><b>5</b><span>optional questions, one at a time</span></div>
  <div class="stat"><b>7</b><span>checks per variety, each with its reason</span></div>
  <div class="stat"><b>EN / HI</b><span>English and Hindi</span></div>
</div>
<h2>Walkthrough: Cuttack, Odisha</h2>
"""]
for f, h, c in STEPS:
    parts.append(f'<figure><img src="{img(f)}" alt="{h}"><figcaption><h3>{h}</h3><p>{c}</p></figcaption></figure>')
parts.append(f"""<h3>7 · Works on a phone</h3>
<div class="phone"><img src="{img('07_phone.png', 600)}" alt="Phone layout">
<div><p>On a phone the search sits on top, the map below it, and the questions and the ranked list follow
underneath, so the whole flow works with one thumb.</p></div></div>

<h2>The five questions</h2>
<p>Each answer is paired with something every variety has (its duration or plant height), so the checks run for
almost every variety, not only the few that record heat or drought tolerance.</p>
<table><tr><th>Question</th><th>What the answer does</th></tr>
{''.join(f'<tr><td>{q}</td><td>{a}</td></tr>' for q, a in QUESTIONS)}</table>

<h2>How the ranking works</h2>
<ul>
<li><b>Same method as District Scoring, turned around:</b> each variety's home districts (where it is registered as
grown) are compared with the farmer's district.</li>
<li><b>Weather:</b> coverage method over the latest 5 years. <b>Soil:</b> soft cosine over the 25 national soil types.
Each variety takes its best home district.</li>
<li><b>Checks never change the order;</b> they add warnings. A check says Warning, No problem found, Not checked
(variety detail missing) or Not relevant to your field.</li>
<li>The checks come from the same rule engine and JSON rule files as the portal; the Hindi text is in the rule files too.</li>
</ul>

<h2>Things to keep in mind</h2>
<div class="note"><ul style="margin:0">
<li>614 of 1,849 kharif rice registrations can be ranked; the rest have no duration class (546), no home district
(659), or home districts that could not be placed (30).</li>
<li>Heat and drought tolerance are recorded for 32 or fewer of the 614, so those checks mostly say "Not checked".</li>
<li>The Hindi is a first translation and should be checked by a native speaker.</li>
<li>This is guidance from weather and soil data, not a guarantee; the page says so and points to the local KVK.</li>
</ul></div>

<footer>Runs locally: <code>farmer_app/backend</code> → <code>python -m uvicorn main:app --port 8010</code>, then open
http://localhost:8010. Screenshots taken from the running app.</footer>
</main></body></html>""")

out = HERE / "farmer_app_overview.html"
out.write_text("".join(parts), encoding="utf8")
print(f"wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")
