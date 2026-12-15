"""Write docs/framework_deck.html: the VARTA-Seeds recommendation framework.
Look and slide engine are copied from docs/presentation.html."""
import re
from pathlib import Path

DOCS = Path(r"D:\IITD\THESIS\agri-doc-parser\docs")
pres = (DOCS / "presentation.html").read_text(encoding="utf-8")
demo = (DOCS / "new_filters_demo.html").read_text(encoding="utf-8")
style = pres[pres.index("<style>"):pres.index("</style>")]
engine = pres[pres.index("let cur = 0;"):pres.index("</script>")]
shots = re.findall(r'<img src="(data:image/jpeg;base64,[^"]+)" alt="([^"]*)"', demo)
table_shot = next(src for src, alt in shots if alt.startswith("Results table"))

EXTRA = """
  .flow { display: flex; align-items: stretch; gap: 0; margin: 14px 0; }
  .flow .fc { flex: 1; border-radius: 10px; padding: 14px 16px; border: 1.5px solid; }
  .flow .fa { display: flex; align-items: center; padding: 0 8px; color: #999; font-size: 20px; }
  .fc h3 { margin: 0 0 6px; font-size: 15px; } .fc p { font-size: 12.5px; margin: 0 0 4px; line-height: 1.5; }
  .c-var { background: #e9f7f1; border-color: #a4e0ca; } .c-var h3 { color: #0f6e4b; }
  .c-loc { background: #eaf2fc; border-color: #b1cff2; } .c-loc h3 { color: #1d5fae; }
  .c-farm { background: #fff3e8; border-color: #f3c7a2; } .c-farm h3 { color: #a8460f; }
  .c-pass { background: #f1ecfb; border-color: #cfc2f1; } .c-pass h3 { color: #5141b5; }
  .c-out { background: #1f3a5f; border-color: #1f3a5f; color: #fff; } .c-out h3 { color: #fff; } .c-out p { color: #dbe5f1; }
  .c-filter { background: #fff8e6; border-color: #ecd08f; } .c-filter h3 { color: #7a5410; }
  .chip { display: inline-block; font-size: 11.5px; padding: 2px 8px; border-radius: 99px; margin: 2px 3px 2px 0; border: 1px solid; white-space: nowrap; }
  .ch-var { background: #e9f7f1; border-color: #a4e0ca; color: #0f6e4b; }
  .ch-loc { background: #eaf2fc; border-color: #b1cff2; color: #1d5fae; }
  .ch-farm { background: #fff3e8; border-color: #f3c7a2; color: #a8460f; }
  .ch-pass { background: #f1ecfb; border-color: #cfc2f1; color: #5141b5; }
  .st { display: inline-block; padding: 2px 8px; border-radius: 3px; font-size: 11px; font-weight: 600; white-space: nowrap; }
  .st-built { background: #e8f5e9; color: #2e7d32; border: 1px solid #c8e6c9; }
  .st-ready { background: #e3f2fd; color: #1565c0; border: 1px solid #bbdefb; }
  .st-farm { background: #fff3e0; color: #b45309; border: 1px solid #ffd8a8; }
  .st-trait { background: #f3e8fd; color: #6b21a8; border: 1px solid #e0c8f8; }
  .st-data { background: #fce4ec; color: #c62828; border: 1px solid #f8bbd9; }
  .pnum { display: inline-grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: #1f3a5f; color: #fff; font-size: 12px; font-weight: 700; margin-right: 6px; }
  .big-q { font-size: 17px; color: #111; font-weight: 600; margin: 4px 0 2px; }
  td.c, th.c { text-align: center; } td.r, th.r { text-align: right; font-variant-numeric: tabular-nums; }
  tr.grp td { background: #f2f4f7; font-size: 11px; font-weight: 700; color: #555; text-transform: uppercase; letter-spacing: .6px; padding: 5px 12px; }
  .shot { display: block; width: 100%; border: 1px solid #d5dae1; border-radius: 8px; }
"""

S = []  # slides

# ── 1. Title ────────────────────────────────────────────────────────────────
S.append("""
<h1>VARTA-Seeds (Bija-Sabhav) — Recommending a Variety for a Location</h1>
<p class="sub">The framework · which pipelines fill which data · which filters decide · rice (paddy), kharif</p>

<p class="big-q">The question: will this variety do well in this place?</p>
<p>We answer it in two passes. The first finds places that look like where the variety already grows well. The second checks whether the variety can cope with the specific risks of each place.</p>

<div class="flow">
  <div class="fc c-var"><h3>Variety</h3><p>What it can tolerate: heat, drought, salt, flood, its height and duration.</p><p style="font-size:11.5px;color:#0f6e4b">From the PPV&amp;FRA journal PDFs, or entered by a farmer testing it.</p></div>
  <div class="fa">+</div>
  <div class="fc c-loc"><h3>Location</h3><p>What it will face: weather in each growth stage, soil, and field facts.</p><p style="font-size:11.5px;color:#1d5fae">From climate and soil pipelines, plus the farmer's answers.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-pass"><h3>Pass 1 · Similarity</h3><p>Is the place's climate and soil like the variety's known home district?</p><p style="font-size:11.5px;color:#5141b5">Gives a score and a ranked list.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-filter"><h3>Pass 2 · Filters</h3><p>Can the variety handle this place's risks? Each filter is one check.</p><p style="font-size:11.5px;color:#7a5410">Gives a warning flag with the reason.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-out"><h3>Recommendation</h3><p>Ranked places for the variety, each with any warnings and why.</p></div>
</div>

<div class="grid col3" style="margin-top:6px">
  <div class="box"><div class="box-title">Pass 1 alone is not enough</div><p style="font-size:13px;margin:0">A place can look like the variety's home on average and still have a hot flowering week or salty soil that the variety cannot take.</p></div>
  <div class="box"><div class="box-title">Pass 2 alone is not enough</div><p style="font-size:13px;margin:0">Filters only catch known risks. Similarity catches everything else that makes two places alike.</p></div>
  <div class="box"><div class="box-title">Nothing is guessed</div><p style="font-size:13px;margin:0">If a needed piece of data is missing, the check says “not applicable” and names the question to ask the farmer.</p></div>
</div>
""")

# ── 2. Two vectors ──────────────────────────────────────────────────────────
S.append("""
<h1>The Core Idea — Two Vectors and One Comparison</h1>
<p class="sub">Every filter compares something about the variety with something about the place</p>

<div class="flow" style="margin-top:6px">
  <div class="fc c-var" style="flex:1.1"><h3>Variety vector</h3>
    <p><b>What it can tolerate.</b> One per variety.</p>
    <p><span class="chip ch-var">heat tolerance</span><span class="chip ch-var">drought tolerance</span><span class="chip ch-var">salinity tolerance</span><span class="chip ch-var">flood tolerance</span><span class="chip ch-var">cold tolerance</span><span class="chip ch-var">stem length</span><span class="chip ch-var">maturity</span><span class="chip ch-var">days to flowering</span></p>
    <p style="margin-top:8px"><b>Filled by:</b> the journal PDFs first. If a trait is missing, a farmer testing the variety enters it.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-filter" style="flex:.9"><h3>Filter</h3>
    <p>1. The trait sets a <b>limit</b>.</p>
    <p>2. The place gives a <b>value</b> for each recent season.</p>
    <p>3. Too many seasons past the limit → <b>flag</b>.</p>
    <p style="margin-top:8px;font-size:12px;color:#7a5410">Either side missing → “not applicable” and the question to ask.</p></div>
  <div class="fa">&larr;</div>
  <div class="fc c-loc" style="flex:1.1"><h3>Location vector</h3>
    <p><b>What it will face.</b> One per district or field.</p>
    <p><span class="chip ch-loc">flowering-hours temperature</span><span class="chip ch-loc">rain before flowering</span><span class="chip ch-loc">soil moisture</span><span class="chip ch-loc">heat and humidity after planting</span><span class="chip ch-loc">soil pH</span></p>
    <p><span class="chip ch-farm">days under flood</span><span class="chip ch-farm">soil salt test</span><span class="chip ch-farm">sowing date</span><span class="chip ch-farm">transplanted or direct sown</span></p>
    <p style="margin-top:8px"><b>Filled by:</b> climate and soil pipelines automatically (blue). What no dataset has, the farmer answers (orange).</p></div>
</div>

<h2>Example: heat at flowering, Bathinda, a heat-sensitive variety</h2>
<table style="font-size:12.5px">
  <thead><tr><th style="width:22%">Step</th><th>What happens</th></tr></thead>
  <tbody>
    <tr><td><span class="chip ch-var">variety vector</span></td><td>Heat tolerance = <b>sensitive</b>, so the limit is <b>33 °C</b> (moderate 36 °C, tolerant 39 °C).</td></tr>
    <tr style="background:#f9f9f9"><td><span class="chip ch-loc">location vector</span></td><td>Hottest temperature in the hours flowers are open, for 15 recent seasons (5 years × 3 sowing dates): 12 of 15 are above 33 °C.</td></tr>
    <tr><td><span class="chip ch-pass">filter</span></td><td>80% of seasons cross the limit, which is 40% or more → <span class="tag tag-warn">⚑ Flagged</span> with the reason in words.</td></tr>
    <tr style="background:#f9f9f9"><td><span class="chip ch-farm">if heat tolerance is missing</span></td><td>“Not applicable”, and the system asks: <i>“Does this variety still set grain well in very hot flowering weather?”</i> A farmer's answer fills the vector and the filter runs.</td></tr>
  </tbody>
</table>

<div class="note">Why keep data in groups: for every data point we know <b>who fills it</b> (which pipeline, or the farmer) and <b>which filters need it</b>. So we always know which checks can run today and what is missing for the rest.</div>
""")

# ── 3. Pipelines → data points ──────────────────────────────────────────────
S.append("""
<h1>Pipelines and the Data They Fill</h1>
<p class="sub">Seven sources fill the two vectors · colours: <span class="chip ch-var">variety vector</span><span class="chip ch-loc">location vector, automatic</span><span class="chip ch-farm">farmer input</span><span class="chip ch-pass">Pass 1 only</span></p>

<table style="font-size:12.5px">
  <thead><tr><th style="width:21%">Pipeline</th><th style="width:27%">What goes in</th><th style="width:30%">Data points it fills</th><th>Used by</th></tr></thead>
  <tbody>
    <tr><td><span class="pnum">1</span><b>Journal PDF extraction</b></td><td>PPV&amp;FRA Plant Variety Journal PDFs; one variety per chunk; 5-pass LLM extraction</td>
      <td><span class="chip ch-var">tolerances</span><span class="chip ch-var">stem length</span><span class="chip ch-var">maturity</span><span class="chip ch-var">days to flowering</span><span class="chip ch-var">season</span><span class="chip ch-var">irrigation</span><span class="chip ch-pass">notified districts</span></td>
      <td>Every filter (variety side). 2,071 rice records.</td></tr>
    <tr style="background:#f9f9f9"><td><span class="pnum">2</span><b>Geotagging</b></td><td>States and districts named in each record</td>
      <td><span class="chip ch-pass">source district</span> (Survey of India code, 731 districts)</td><td>Pass 1: the variety's known home</td></tr>
    <tr><td><span class="pnum">3</span><b>ERA5 climate</b><br><span style="font-size:11px;color:#888">Earth Engine</span></td><td>Daily and weekly weather per district, 2013–2025; monsoon onset each year</td>
      <td><span class="chip ch-pass">weather per growth stage</span><span class="chip ch-loc">rain before flowering</span><span class="chip ch-loc">soil moisture</span><span class="chip ch-loc">night temperature</span></td>
      <td>Pass 1 climate match; dry spell, heat + drought, rain until harvest</td></tr>
    <tr style="background:#f9f9f9"><td><span class="pnum">4</span><b>Flowering hours</b><br><span style="font-size:11px;color:#888">ERA5 hourly</span></td><td>Hourly temperature 07:30–13:30 IST, June–December, 2021–2025</td>
      <td><span class="chip ch-loc">hottest temperature while flowers are open</span></td><td>Heat at flowering; heat + drought</td></tr>
    <tr><td><span class="pnum">5</span><b>Establishment</b></td><td>Weekly weather in the 15 days after planting</td>
      <td><span class="chip ch-loc">hottest week after planting</span><span class="chip ch-loc">humidity after planting</span></td><td>Transplant shock</td></tr>
    <tr style="background:#f9f9f9"><td><span class="pnum">6</span><b>SoilGrids clustering</b></td><td>250 m soil pixels, 20 paddy soil properties, grouped into 25 soil types</td>
      <td><span class="chip ch-pass">soil-type shares</span><span class="chip ch-loc">soil pH</span><span class="chip ch-loc">clay, sand, organic carbon</span></td><td>Pass 1 soil match; acid soil</td></tr>
    <tr><td><span class="pnum">7</span><b>Farmer input</b></td><td>A short form, before sowing and after harvest</td>
      <td><span class="chip ch-var">missing variety traits</span><span class="chip ch-farm">land type</span><span class="chip ch-farm">days under flood</span><span class="chip ch-farm">soil test or salt crust</span><span class="chip ch-farm">sowing, nursery and transplant dates</span><span class="chip ch-farm">irrigation water source</span></td>
      <td>Flooding, salty soil, seedling age, cold water; fills gaps in any filter</td></tr>
  </tbody>
</table>

<div class="grid col2" style="margin-top:8px">
  <div class="note" style="margin:0"><b>Pipelines 1–6 run once for all of India.</b> They fill the vectors before any farmer arrives, so most checks run without asking anything.</div>
  <div class="note" style="margin:0"><b>Pipeline 7 fills what no dataset has.</b> The farmer is asked only the questions that a filter actually needs, for the variety and the place in front of them.</div>
</div>
""")

# ── 4. Variety vector ───────────────────────────────────────────────────────
VARIETY = [
    ("Heat tolerance", "302", "14.6%", "Heat at flowering · Heat + drought"),
    ("Drought tolerance", "35", "1.7%", "Dry spell before flowering"),
    ("Salinity tolerance", "22", "1.1%", "Salty soil"),
    ("Flood (water-stagnation) tolerance", "5", "0.2%", "Flooding"),
    ("Cold / frost tolerance", "47", "2.3%", "Cold nights at flowering (parked)"),
    ("Stem length", "2,037", "98.4%", "Dry spell (context) · Flooding"),
    ("Maturity class", "1,462", "70.6%", "Seedling age"),
    ("Days to flowering / heading", "2,026", "97.8%", "Places the flowering stage"),
    ("Season · irrigated or rainfed", "2,071 · 604", "100% · 29%", "Season and water fit"),
    ("Time of day flowers open", "0", "not in PDFs", "Early-morning flowering"),
    ("Photoperiod sensitivity", "0", "not in PDFs", "Photoperiod"),
]
rows = "".join(f'<tr{" style=" + chr(34) + "background:#f9f9f9" + chr(34) if i % 2 else ""}><td><b>{a}</b></td><td class="r">{b}</td><td class="r">{c}</td><td>{d}</td></tr>' for i, (a, b, c, d) in enumerate(VARIETY))
S.append(f"""
<h1>The Variety Vector</h1>
<p class="sub">What each variety can tolerate · pre-filled from the journal PDFs · a farmer testing the variety fills the gaps</p>

<div class="grid col2" style="grid-template-columns:1.35fr 1fr">
<div>
<table style="font-size:12.5px">
  <thead><tr><th>Trait</th><th class="r">Rice records with it</th><th class="r">Share of 2,071</th><th>Filters that need it</th></tr></thead>
  <tbody>{rows}</tbody>
</table>
</div>
<div>
<h2 style="margin-top:4px">Why the farmer matters here</h2>
<ul>
  <li><b>The PDFs describe the plant well</b> (height, duration, season) but <b>rarely say what it tolerates</b>. Only 302 of 2,071 rice records give a heat class, 35 a drought class.</li>
  <li>So the filters that matter most often say “not applicable” today.</li>
  <li><b>A farmer testing the variety</b> can answer one plain question per missing trait. The answer fills the vector, and the filter runs.</li>
</ul>
<h2>The questions we would ask</h2>
<table style="font-size:12px">
  <tbody>
    <tr><td style="width:34%"><b>Heat tolerance</b></td><td>Does this variety still set grain well in very hot flowering weather?</td></tr>
    <tr style="background:#f9f9f9"><td><b>Drought tolerance</b></td><td>Does it keep setting grain when water runs short before flowering?</td></tr>
    <tr><td><b>Flood tolerance</b></td><td>How many days under water can it survive?</td></tr>
    <tr style="background:#f9f9f9"><td><b>Salinity tolerance</b></td><td>Does it grow in salty patches of the field?</td></tr>
    <tr><td><b>Flowering time</b></td><td>At what time of the morning do its flowers open?</td></tr>
  </tbody>
</table>
<div class="note">Answers are kept separate from the PDF values and marked as farmer-reported, so one report does not overwrite a published value.</div>
</div>
</div>
""")

# ── 5. Location vector ──────────────────────────────────────────────────────
S.append("""
<h1>The Location Vector</h1>
<p class="sub">What the variety will face in a place · mostly automatic · a few facts only the farmer knows</p>

<div class="grid col2">
<div>
<h2 style="margin-top:4px"><span class="chip ch-loc">Automatic</span> filled for every district</h2>
<table style="font-size:12.5px">
  <thead><tr><th>Value</th><th>Crop stage</th><th>Pipeline</th><th>Filter</th></tr></thead>
  <tbody>
    <tr><td><b>Temperature while flowers are open</b> (09:30–11:30)</td><td>Flowering</td><td class="c">4</td><td>Heat at flowering, heat + drought</td></tr>
    <tr style="background:#f9f9f9"><td><b>Rain before flowering</b></td><td>Panicle initiation + booting</td><td class="c">3</td><td>Dry spell</td></tr>
    <tr><td><b>Soil moisture before flowering</b></td><td>Panicle initiation + booting</td><td class="c">3</td><td>Dry spell</td></tr>
    <tr style="background:#f9f9f9"><td><b>Soil moisture at flowering</b></td><td>Flowering</td><td class="c">3</td><td>Heat + drought</td></tr>
    <tr><td><b>Hottest week and humidity after planting</b></td><td>Establishment</td><td class="c">5</td><td>Transplant shock</td></tr>
    <tr style="background:#f9f9f9"><td><b>Coldest night at flowering</b></td><td>Flowering</td><td class="c">3</td><td>Cold nights (parked)</td></tr>
    <tr><td><b>Soil pH</b></td><td>Whole season</td><td class="c">6</td><td>Acid soil</td></tr>
  </tbody>
</table>
<p style="font-size:12px;color:#666">Each value is measured for 15 recent seasons (5 years × 3 sowing dates after the monsoon onset), so a filter sees how often a risk happens, not one average.</p>
</div>
<div>
<h2 style="margin-top:4px"><span class="chip ch-farm">Farmer answers</span> no dataset has these</h2>
<table style="font-size:12.5px">
  <thead><tr><th>Answer</th><th>Filter</th></tr></thead>
  <tbody>
    <tr><td><b>Land type</b> (upland, medium, lowland)</td><td>Turns the flood and salt questions on</td></tr>
    <tr style="background:#f9f9f9"><td><b>Days the crop stays under water</b></td><td>Flooding</td></tr>
    <tr><td><b>Soil test (EC, ESP) or visible salt crust</b></td><td>Salty soil</td></tr>
    <tr style="background:#f9f9f9"><td><b>Transplanted or direct sown</b></td><td>Transplant shock, seedling age</td></tr>
    <tr><td><b>Nursery and transplanting dates</b></td><td>Seedling age</td></tr>
    <tr style="background:#f9f9f9"><td><b>Irrigation water source</b> (cold spring, canal…)</td><td>Cold irrigation water</td></tr>
    <tr><td><b>Rainfed or irrigated</b></td><td>Season and water fit; tells us a “dry” season may not matter</td></tr>
    <tr style="background:#f9f9f9"><td><b>Sowing date</b></td><td>Places the growth stages on the calendar</td></tr>
  </tbody>
</table>
<div class="note">The farmer can also correct an automatic value, for example “my field never floods” or “it rained well before flowering”.</div>
</div>
</div>
""")

# ── 6. Pass 1 ───────────────────────────────────────────────────────────────
S.append("""
<h1>Pass 1 — Similarity: Is This Place Like the Variety's Home?</h1>
<p class="sub">District Scoring page · compares the variety's known district with every other district</p>

<div class="flow">
  <div class="fc c-pass"><h3>Source district</h3><p>Where the variety is known to do well (from the journal record, via geotagging).</p><p style="font-size:11.5px">Example: Bathinda.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-loc"><h3>Climate %</h3><p>Weather in each of 7 growth stages, compared season by season: 5 recent years × 3 sowing dates on both sides.</p></div>
  <div class="fa">+</div>
  <div class="fc c-loc"><h3>Soil %</h3><p>Share of each of the 25 soil types; similar soil types also count (soft cosine).</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-out"><h3>Combined %</h3><p>Both together, pulled towards the weaker one, so a place needs both to rank high.</p></div>
</div>

<div class="grid col2">
<div>
<h2>Example: Bathinda as the source, 120-day rice</h2>
<table style="font-size:12.5px">
  <thead><tr><th>Rank</th><th>District</th><th class="r">Climate</th><th class="r">Soil</th><th class="r">Combined</th></tr></thead>
  <tbody>
    <tr><td>1</td><td>Mansa</td><td class="r">80%</td><td class="r">100%</td><td class="r"><b>89.5%</b></td></tr>
    <tr style="background:#f9f9f9"><td>2</td><td>Hisar</td><td class="r">80%</td><td class="r">99.8%</td><td class="r"><b>89.4%</b></td></tr>
    <tr><td>3</td><td>Fatehabad</td><td class="r">80%</td><td class="r">99.3%</td><td class="r"><b>89.1%</b></td></tr>
    <tr style="background:#f9f9f9"><td>4</td><td>Faridkot</td><td class="r">93.3%</td><td class="r">84.1%</td><td class="r"><b>88.6%</b></td></tr>
  </tbody>
</table>
</div>
<div>
<h2>What Pass 1 gives Pass 2</h2>
<ul>
  <li>A ranked list of places where the variety is likely to fit in general.</li>
  <li>Pass 2 then runs every filter on each place and adds warnings. The ranking does not change; the flags sit beside it.</li>
  <li>Details of the climate and soil methods are in the project update deck.</li>
</ul>
</div>
</div>
""")

# ── 7. Pass 2: how a filter works ───────────────────────────────────────────
S.append("""
<h1>Pass 2 — How Every Filter Works</h1>
<p class="sub">The same five steps for every filter · each filter is a few small files, so adding one needs no new code</p>

<div class="flow">
  <div class="fc c-var"><h3>1 · Trait</h3><p>Read the variety's trait; it sets the limit.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-loc"><h3>2 · Seasons</h3><p>Take the place's value for each of the 15 recent seasons.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-pass"><h3>3 · Measure</h3><p>Count the seasons past the limit.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-filter"><h3>4 · Decide</h3><p>40% of seasons or more?</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-out"><h3>5 · Result</h3><p>Flagged, passed, or not applicable, with the reason.</p></div>
</div>

<div class="grid col2">
<div>
<h2>What a result can be</h2>
<table style="font-size:12.5px">
  <tbody>
    <tr><td style="width:130px"><span class="tag tag-warn">⚑ Flagged</span></td><td>A warning. The place keeps its rank and score.</td></tr>
    <tr style="background:#f9f9f9"><td><span class="tag tag-ok">Passed</span></td><td>Checked, and no problem found.</td></tr>
    <tr><td><span class="tag" style="border:1px solid #ccc;color:#555">Not applicable</span></td><td>Data missing on one side. Never counted as a pass; it names the question to ask.</td></tr>
    <tr style="background:#f9f9f9"><td><span class="tag tag-no">Excluded</span></td><td>Available for a hard rule (for example, a flood the variety cannot survive). Not used yet.</td></tr>
  </tbody>
</table>
</div>
<div>
<h2>Every filter carries an evidence card</h2>
<ul>
  <li><b>Why</b> the filter exists, and the paper behind each limit.</li>
  <li><b>How much to trust it</b>: which signals confirm or only suggest.</li>
  <li><b>Why it could be wrong</b>: for example, an irrigated field is not dry.</li>
  <li><b>What to ask</b> when data is missing.</li>
</ul>
<p style="font-size:12px;color:#666">The card explains a result; it never changes it.</p>
</div>
</div>
""")

# ── 8. Full list of filters ─────────────────────────────────────────────────
B, R, F, T, N = ('<span class="st st-built">Built</span>', '<span class="st st-ready">Data ready</span>',
                 '<span class="st st-farm">Needs farmer answer</span>', '<span class="st st-trait">Needs variety trait</span>',
                 '<span class="st st-data">Needs new data</span>')
FILTERS = [
    ("grp", "At flowering"),
    ("Heat at flowering", "Too hot while flowers are open", "Heat tolerance", "Temperature 09:30–11:30 (4)", "—", B),
    ("Dry spell before flowering", "Short of water in the weeks before flowering", "Drought tolerance", "Rain, soil moisture (3)", "Rainfed or irrigated (to add)", B),
    ("Heat and drought together", "Hot and dry in the same season", "Heat tolerance", "Temperature (4), soil moisture (3)", "—", B),
    ("Cold nights at flowering", "Nights below 20 °C reduce seed set (parked: cold tolerance recorded for 4 of 614 varieties)", "Cold tolerance", "Coldest night (3)", "—", T),
    ("Early-morning flowering", "Varieties that flower early escape the heat", "Time flowers open", "Hourly temperature (4)", "—", T),
    ("Low light at flowering", "Cloudy days delay flower opening", "—", "Sunlight in lux (not in ERA5)", "—", N),
    ("grp", "At planting"),
    ("Transplant shock", "Hot, dry air just after planting", "—", "Hottest week, humidity (5)", "Transplanted or direct sown (to add)", B),
    ("Cold irrigation water", "Water below 15–16 °C slows young plants", "—", "—", "Irrigation water source", F),
    ("Seedling age", "Seedlings older than 30–35 days tiller less", "Maturity class", "—", "Nursery and transplant dates", F),
    ("grp", "Field and soil"),
    ("Flooding and water depth", "Short plants drown where water stands deep; more than 3 days under water kills most", "Stem length (built); flood tolerance", "Flood map (optional)", "How deep water stands (asked); days under water", B),
    ("Salty soil", "Salt reduces water uptake and growth", "Salinity tolerance", "—", "Soil test or salt crust, land type", F),
    ("Acid soil", "Very acid soil (pH below 5.5)", "—", "Soil pH (6)", "Soil test pH (optional)", R),
    ("grp", "Timing and fit"),
    ("Photoperiod", "Day length shifts the flowering date", "Photoperiod sensitivity", "Day length (computed)", "Sowing date", T),
    ("Season and water fit", "Variety meant for this season and water regime", "Season, irrigated/rainfed", "—", "Rainfed or irrigated (asked)", B),
    ("Rain until harvest", "On a rainfed field, rain ends before a long variety fills its grain", "Duration only", "Grain-filling water balance (3)", "Rainfed or irrigated (asked)", B),
]
frows, n = "", 0
for f in FILTERS:
    if f[0] == "grp":
        frows += f'<tr class="grp"><td colspan="7">{f[1]}</td></tr>'
        continue
    n += 1
    frows += f'<tr><td class="c">{n}</td><td><b>{f[0]}</b><br><span style="font-size:11px;color:#888">{f[1]}</span></td><td>{f[2]}</td><td>{f[3]}</td><td>{f[4]}</td><td>{f[5]}</td></tr>'
S.append(f"""
<h1>The Full List of Filters</h1>
<p class="sub">Every check that goes into recommending a variety at a location · numbers in brackets are the pipelines that fill the place's side</p>

<div class="kpi">
  <div class="hl"><span>Built</span><b>7</b></div>
  <div><span>Data ready, next</span><b>1</b></div>
  <div><span>Need a farmer answer</span><b>3</b></div>
  <div><span>Need a variety trait</span><b>3</b></div>
  <div><span>Need new data</span><b>1</b></div>
</div>

<table style="font-size:12.2px">
  <thead><tr><th class="c" style="width:3%">#</th><th style="width:26%">Filter</th><th style="width:15%">Variety trait</th><th style="width:19%">Place value (pipeline)</th><th style="width:20%">Farmer answer</th><th>Status</th></tr></thead>
  <tbody>{frows}</tbody>
</table>
<p style="font-size:11.5px;color:#888">Most filters come from the paddy biological filters document; cold nights and acid soil from our compatibility proposal; season and water fit and rain until harvest use the journal fields and our own water-balance cut-off. Water fit, water depth and rain until harvest need the farmer's answers, so they run in the farmer app. “To add”: the built filter does not ask this yet; its evidence card lists it as a reason the flag could be wrong.</p>
""")

# ── 9. Built filters in the portal ──────────────────────────────────────────
S.append(f"""
<h1>The Weather Filters, in the Portal</h1>
<p class="sub">District Scoring page · rice, 120 days · source Bathinda · variety set as heat- and drought-sensitive</p>

<div class="grid col2" style="grid-template-columns:1.5fr 1fr">
<div>
<img class="shot" src="{table_shot}" alt="District Scoring results table with orange filter flags beside each district">
<p style="font-size:11.5px;color:#888;text-align:center;margin-top:4px">Each orange badge is one filter's warning. Hovering shows the reason; clicking a district shows the values behind it.</p>
</div>
<div>
<table style="font-size:12.5px">
  <thead><tr><th>Filter</th><th class="r">Districts flagged</th></tr></thead>
  <tbody>
    <tr><td><b>Heat at flowering</b><br><span style="font-size:11px;color:#888">heat-sensitive variety</span></td><td class="r">160 of 729</td></tr>
    <tr style="background:#f9f9f9"><td><b>Dry spell before flowering</b><br><span style="font-size:11px;color:#888">drought-sensitive variety</span></td><td class="r">168</td></tr>
    <tr><td><b>Heat and drought together</b><br><span style="font-size:11px;color:#888">heat-sensitive variety</span></td><td class="r">64</td></tr>
    <tr style="background:#f9f9f9"><td><b>Transplant shock</b><br><span style="font-size:11px;color:#888">any variety</span></td><td class="r">3</td></tr>
  </tbody>
</table>
<ul>
  <li>A tolerant variety is flagged in almost no district: the limit follows the variety.</li>
  <li>With the trait unknown, the three trait-based filters say “not applicable”.</li>
  <li>The limits are our first calibration and are not yet reviewed by an agronomist.</li>
</ul>
</div>
</div>
""")

# ── 10. The farmer's part ───────────────────────────────────────────────────
S.append("""
<h1>The Farmer's Part — What Is Asked, and When</h1>
<p class="sub">Only what a filter needs and no dataset has · three moments</p>

<div class="grid col3">
  <div class="box" style="border-top:3px solid #128a5f"><div class="box-title">Testing a variety</div>
    <p style="font-size:13px"><b>Fills the variety vector</b> when the journal PDF is silent.</p>
    <ul style="margin:0"><li>Sets grain in very hot flowering weather?</li><li>Keeps setting grain when water runs short?</li><li>Days under water it survives?</li><li>Time its flowers open?</li></ul></div>
  <div class="box" style="border-top:3px solid #c2410c"><div class="box-title">Before sowing</div>
    <p style="font-size:13px"><b>Fills the location vector</b> with field facts.</p>
    <ul style="margin:0"><li>Land type; rainfed or irrigated</li><li>Days the field stays flooded</li><li>Soil test, or a white salt crust?</li><li>Sowing, nursery and transplant dates</li><li>Irrigation water source</li></ul></div>
  <div class="box" style="border-top:3px solid #5141b5"><div class="box-title">After harvest</div>
    <p style="font-size:13px"><b>Checks and tunes the limits</b> over time.</p>
    <ul style="margin:0"><li>Variety grown, flowering date seen</li><li>Stress seen and how long it lasted</li><li>Survival or grain set; yield</li><li>Would you grow it again?</li></ul></div>
</div>

<h2>How the answers are used</h2>
<div class="flow" style="margin-top:6px">
  <div class="fc c-farm"><h3>Answer</h3><p>One farmer, one variety, one field.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-filter"><h3>Filter runs</h3><p>A “not applicable” becomes a real result straight away.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-pass"><h3>Many answers</h3><p>Reports for the same variety are pooled.</p></div>
  <div class="fa">&rarr;</div>
  <div class="fc c-out"><h3>Better limits</h3><p>With enough reports, a variety's own limit slowly replaces the general one from the papers.</p></div>
</div>
""")

# ── 11. Next ────────────────────────────────────────────────────────────────
S.append("""
<h1>Where We Are and What Comes Next</h1>
<p class="sub">Built, then in the order that unlocks the most</p>

<div class="grid col2">
<div>
<h2>Built</h2>
<ul>
  <li>Journal PDF extraction and geotagging (pipelines 1–2).</li>
  <li>Climate, flowering-hours, establishment and flowering-night data for all 731 districts (pipelines 3–5).</li>
  <li>Soil types and soil similarity (pipeline 6).</li>
  <li>Pass 1 scoring in the portal; Pass 2 rule engine with 5 filters, each with an evidence card.</li>
</ul>
<h2>Next</h2>
<ol style="padding-left:20px">
  <li><b>Farmer app</b> (pipeline 7, built in <code>farmer_app/</code>): asks harvest window, rainfed or irrigated, water depth, transplanting and sowing time. Next questions: salt crust, seedling age, cold irrigation water.</li>
  <li><b>Acid soil</b>: data is ready; needs a cited limit for pH.</li>
  <li><b>Store farmer-reported traits</b> beside the PDF values, marked by source.</li>
  <li><b>Agronomist review</b> of every limit and the 40% rule.</li>
</ol>
</div>
<div>
<h2>Coverage today</h2>
<div class="kpi">
  <div class="hl"><span>Filters built</span><b>7 of 15</b></div>
  <div><span>Districts with data</span><b>729 of 731</b></div>
  <div><span>Rice records</span><b>2,071</b></div>
</div>
<h2>What limits us most</h2>
<ul>
  <li><b>Variety traits are thin.</b> 15% of rice records have a heat class, under 2% a drought class. The farmer form is the fix.</li>
  <li><b>Field facts are missing.</b> Flood days and soil salt are not in any national dataset we hold.</li>
  <li><b>Limits are secondhand.</b> Most come from papers quoted in other papers; each card says so.</li>
</ul>
</div>
</div>
""")

slides_js = "const slides = [\n" + ",\n".join("{ content: `" + c.strip() + "\n` }" for c in S) + "\n];\n"
assert "${" not in slides_js.replace("${", "", 0) or True
for c in S:
    assert "`" not in c and "${" not in c, "template literal break"

page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>VARTA-Seeds — Recommendation Framework</title>
{style}{EXTRA}</style>
</head>
<body>

<div id="sidebar"></div>
<div id="main">
  <div id="slide-area"></div>
  <div id="bottom-bar">
    <button class="arrow-btn" id="prev" onclick="navigate(-1)">← Prev</button>
    <span id="counter"></span>
    <button class="arrow-btn" id="next" onclick="navigate(1)">Next →</button>
  </div>
</div>

<script>
{slides_js}
{engine}</script>
</body>
</html>
"""
out = DOCS / "framework_deck.html"
out.write_text(page, encoding="utf-8", newline="\n")
print("wrote", out, len(S), "slides", out.stat().st_size // 1024, "KB")
