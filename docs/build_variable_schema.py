"""Check tools/rules/crops/rice/variables.json against our data, measure it, and
write docs/variable_schema.html.

Run from the repo root:  python docs/build_variable_schema.py

Stops with an error if the registry names a column that does not exist, a Part B
or Part C row has no outcome (or a row that is not on those pages), or an id
repeats. Coverage and districts-firing numbers on the page are measured here.
"""

import collections
import csv
import glob
import html
import json
import re
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REG = json.loads((ROOT / "tools/rules/crops/rice/variables.json").read_text(encoding="utf-8"))
YEARS = range(2021, 2026)
DURATIONS = ("short", "medium", "long")
FIRE_SHARE = 0.4
esc = html.escape


# ── Checks ───────────────────────────────────────────────────────────────────

def part_rows(name):
    text = (ROOT / "docs" / name).read_text(encoding="utf-8")
    return [html.unescape(x).strip() for x in re.findall(r'<td class="name">(.*?)</td>', text)]


def load_rice():
    rows = []
    for path in glob.glob(str(ROOT / "json/*.json")):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(data, dict):
            data = data.get("records") or data.get("varieties") or list(data.values())
        rows += [r for r in data if isinstance(r, dict) and str(r.get("crop_name")).lower() == "rice"]
    return rows


def read_path(record, path):
    value = record
    for part in path.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    if isinstance(value, dict):   # pest lists: filled only if some list has an entry
        return value if any(isinstance(v, list) and v for v in value.values()) else None
    return value if value not in (None, "", [], {}) else None


def header(path):
    with open(path, encoding="utf-8") as f:
        return next(csv.reader(f))


def check(rice):
    variables = REG["variables"]
    ids = [v["id"] for v in variables] + [h["id"] for h in REG["held_back"]]
    dup = [i for i, n in collections.Counter(ids).items() if n > 1]
    assert not dup, f"repeated ids: {dup}"

    known_stage = set()
    for d in DURATIONS:
        known_stage |= set(header(ROOT / f"era5/stage_features_soi/era5_stage_features_2024_{d}_rice_on0.csv"))
    known_weekly = set(header(ROOT / "era5/weekly_soi/ERA5_weekly_2024.csv"))
    for v in variables:
        cols = v.get("columns", {})
        missing = [c for c in cols.get("stage_files", []) if c not in known_stage]
        missing += [c for c in cols.get("weekly_files", []) if c not in known_weekly]
        assert not missing, f"{v['id']}: no such column {missing}"
        for path in v.get("paths", []):
            assert any(read_path(r, path) is not None for r in rice), f"{v['id']}: no rice record has {path}"
        for trait in v.get("pairs_with", []):
            assert trait in ids and next(x for x in variables if x["id"] == trait)["group"] == "V", f"{v['id']}: bad pair {trait}"

    out = REG["part_bc_outcomes"]
    for key, page in (("part_b", "part_b_non_passport_variables.html"), ("part_c", "part_c_biological_variables.html")):
        rows = part_rows(page)
        assert len(rows) == len(set(rows)), f"{page}: repeated row"
        diff = set(rows) ^ set(out[key])
        assert not diff, f"{key}: rows and outcomes differ: {sorted(diff)}"
        for name, (group, target, reason) in out[key].items():
            assert group in ("A", "V", "B", "C", "held", "removed"), name
            assert reason, name
            assert (target is None) == (group == "removed"), name
            if target:
                assert target in ids, f"{name}: unknown target {target}"
    return len(part_rows("part_b_non_passport_variables.html")), len(part_rows("part_c_biological_variables.html"))


# ── Measurements ─────────────────────────────────────────────────────────────

def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def fires(per_district):
    """Districts crossing in at least FIRE_SHARE of their cases, and how many had data."""
    vals = [sum(v) / len(v) for v in per_district.values() if len(v) >= 3]
    return sum(x >= FIRE_SHARE for x in vals), len(vals)


def measure_climate():
    weekly = collections.defaultdict(dict)
    for y in YEARS:
        with open(ROOT / f"era5/weekly_soi/ERA5_weekly_{y}.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                weekly[(y, r["ADM2_CODE"])][int(r["week_num"])] = r

    out = {}
    for dur in DURATIONS:
        cfg = json.loads((ROOT / f"tools/era5/crops/rice_{dur}_kharif.json").read_text(encoding="utf-8"))
        stages = {s["slug"]: s for s in cfg["stages"]}
        cases = []
        for y in YEARS:
            for o in (0, 1, 2):
                with open(ROOT / f"era5/stage_features_soi/era5_stage_features_{y}_{dur}_rice_on{o}.csv", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        r["_y"] = y
                        cases.append(r)

        def weeks(r, slug):
            """The same weeks build_stage_vectors uses; monsoon_onset_week already includes the offset."""
            base = int(float(r["monsoon_onset_week"]))
            s = stages[slug]
            w = weekly[(r["_y"], r["ADM2_CODE"])]
            return [w[k] for k in range(base + s["day_start"] // 7, base + s["day_end"] // 7 + 1) if k in w]

        def col(rows, name):
            return [v for v in (num(x.get(name)) for x in rows) if v is not None]

        # national driest-fifth cut-off for soil moisture
        sm_all = []
        for r in cases:
            a, b = num(r["s3_soil_moisture"]), num(r["s4_soil_moisture"])
            r["_sm"] = None if a is None or b is None else (a + b) / 2
            if r["_sm"] is not None:
                sm_all.append(r["_sm"])
        sm_cut = st.quantiles(sm_all, n=5)[0]
        sm5_cut = st.quantiles([v for v in (num(r["s5_soil_moisture"]) for r in cases) if v is not None], n=5)[0]
        rain_cut = {"short": 210, "medium": 225, "long": 210}[dur]

        hit = collections.defaultdict(lambda: collections.defaultdict(list))
        vals = collections.defaultdict(lambda: collections.defaultdict(list))   # per-district case values, for charts
        # Flowering-hours maximum, a separate dataset (tools/era5/build_anthesis.py).
        anthesis = {}
        for y in YEARS:
            for o in (0, 1, 2):
                with open(ROOT / f"era5/anthesis_soi/anthesis_{y}_{dur}_rice_on{o}.csv", encoding="utf-8") as f:
                    for a in csv.DictReader(f):
                        anthesis[(y, o, a["ADM2_CODE"])] = num(a["s5_anthesis_tmax_C"])
        for r in cases:
            d = r["ADM2_CODE"]
            am = anthesis.get((r["_y"], int(float(r["onset_offset"])), str(int(float(d)))) if d else None)
            if am is not None:
                vals["anthesis_tmax_c"][d].append(am)
                for t in (33, 36, 39):
                    hit[f"amax_{t}"][d].append(am > t)
            tmax = num(r["s5_temp_max_C"])
            if tmax is not None:
                vals["flowering_tmax_c"][d].append(tmax)
                for t in (33, 35, 36, 39):
                    hit[f"tmax_{t}"][d].append(tmax > t)
            sm5 = num(r["s5_soil_moisture"])
            if sm5 is not None:
                vals["flowering_soil_moisture"][d].append(sm5)
                hit["sm5_fifth"][d].append(sm5 < sm5_cut)
            days = num(r["s5_heat_stress_days"])
            if days is not None:
                hit["heat_days"][d].append(days >= 1)
            s6 = num(r["s6_temp_mean_C"])
            if s6 is not None:
                hit["s6_mean_32"][d].append(s6 > 32)
            a, b = num(r["s3_rainfall_mm"]), num(r["s4_rainfall_mm"])
            if a is not None and b is not None:
                vals["pre_flowering_rainfall_mm"][d].append(a + b)
                hit["rain"][d].append(a + b < rain_cut)
            if r["_sm"] is not None:
                vals["pre_flowering_soil_moisture"][d].append(r["_sm"])
                hit["sm_fifth"][d].append(r["_sm"] < sm_cut)
                hit["sm_02"][d].append(r["_sm"] < 0.2)
            if r["monsoon_onset_week"] in ("", None):
                continue
            tn = col(weeks(r, "s5"), "weekly_temp_min_C")
            if tn:
                vals["flowering_tmin_c"][d].append(min(tn))
                hit["cold_20"][d].append(min(tn) < 20)
                hit["warm_30"][d].append(max(tn) > 30)
            first = weeks(r, "s1")
            tx, rh = col(first, "weekly_temp_max_C"), col(first, "weekly_rh_pct")
            if tx and rh:
                vals["establishment_tmax_c"][d].append(max(tx))
                vals["establishment_rh_pct"][d].append(st.mean(rh))
                hit["shock"][d].append(max(tx) > 36 and st.mean(rh) < 45)
        out[dur] = {k: fires(v) for k, v in hit.items()}
        out[dur]["sm_cut"] = round(sm_cut, 3)
        out[dur]["medians"] = {k: [st.median(x) for x in v.values() if len(x) >= 3] for k, v in vals.items()}
        out[dur]["same_heat"] = {d for d, v in hit["heat_days"].items() if sum(v) / len(v) >= FIRE_SHARE} == \
                                {d for d, v in hit["tmax_35"].items() if len(v) >= 3 and sum(v) / len(v) >= FIRE_SHARE}
    return out


def measure_soil():
    gc = ROOT / "soil/global_clusters"
    cen = json.loads((gc / "rice_short_kharif_soi_centroids.json").read_text(encoding="utf-8"))
    norm = json.loads((gc / "rice_short_kharif_soi_norm_stats.json").read_text(encoding="utf-8"))
    cols, cents = cen["feature_cols"], cen["centroids"]
    layers = ["phh2o_0_5", "phh2o_5_15", "phh2o_15_30"]
    ph_c = [st.mean(c[cols.index(f)] * norm[f]["iqr"] + norm[f]["median"] for f in layers) for c in cents]
    districts = json.loads((gc / "rice_short_kharif_soi_district_labels_full.json").read_text(encoding="utf-8"))["districts"]
    ph = [sum(ph_c[int(k)] * n for k, n in d["cluster_pixel_counts"].items()) / d["total_pixel_count"]
          for d in districts if d["total_pixel_count"]]
    return {"n": len(ph), "min": round(min(ph), 2), "median": round(st.median(ph), 2), "max": round(max(ph), 2),
            "below_55": sum(x < 5.5 for x in ph), "above_85": sum(x > 8.5 for x in ph), "values": ph}


def measure_traits(rice):
    return {v["id"]: sum(any(read_path(r, p) is not None for p in v["paths"]) for r in rice)
            for v in REG["variables"] if v["group"] == "V" and v.get("paths")}


# ── Page ─────────────────────────────────────────────────────────────────────

CSS = """
:root{--ink:#1c2c22;--muted:#5d6e63;--line:#d7e2d9;--bg:#f5f8f5;--card:#fff;--green:#17613c;--green-soft:#e6f3e9;--red:#9c4035;--red-soft:#fae9e6;--gold:#8d6115;--gold-soft:#fff4dc;--blue:#1f648c;--blue-soft:#e7f3fa;--violet:#684991;--violet-soft:#f1ebfa}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}.wrap{max-width:1200px;margin:auto}
header{background:#123b27;color:#fff;padding:41px 22px 35px}.eyebrow{margin:0 0 8px;text-transform:uppercase;letter-spacing:.11em;font-size:12px;font-weight:800;color:#c7e5d0}h1{margin:0;font-size:30px;line-height:1.18}.sub{max-width:830px;margin:11px 0 0;color:#d9eadc}
main{padding:25px 22px 50px}.intro{background:var(--card);border:1px solid var(--line);border-left:5px solid var(--green);padding:16px 18px;border-radius:10px;margin-bottom:18px}.intro p{margin:0 0 8px}.intro p:last-child{margin:0}.intro ul{margin:6px 0 0;padding-left:20px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;margin:18px 0}.head{padding:16px 18px;background:var(--green-soft);display:flex;align-items:center;gap:12px}.head h2{font-size:20px;margin:0}.head p{margin:2px 0 0;color:var(--muted);font-size:13px}.count{margin-left:auto;color:var(--green);font-size:12px;font-weight:800;white-space:nowrap}
.scroll{overflow-x:auto}table{width:100%;min-width:860px;border-collapse:collapse}th,td{padding:10px 13px;border-top:1px solid var(--line);text-align:left;vertical-align:top}th{background:#fafdfa;color:#506057;text-transform:uppercase;letter-spacing:.04em;font-size:12px}
td.name{font:600 13px ui-monospace,SFMono-Regular,Consolas,monospace;color:#174e33;white-space:nowrap}td.num{font-variant-numeric:tabular-nums;white-space:nowrap}td.note{color:#405047;font-size:14px}td.thr{min-width:210px}td.fire{min-width:130px}
.tag{font-size:12px;font-weight:800;border-radius:99px;padding:3px 9px;white-space:nowrap;display:inline-block}.ready{background:var(--green-soft);color:var(--green)}.rebuild{background:var(--blue-soft);color:var(--blue)}.export{background:var(--gold-soft);color:var(--gold)}.farmer{background:var(--violet-soft);color:var(--violet)}.held{background:var(--red-soft);color:var(--red)}
details summary{cursor:pointer;padding:14px 18px;font-weight:700}footer{font-size:13px;color:var(--muted);margin-top:22px}
@media(max-width:650px){header{padding:32px 18px}h1{font-size:25px}main{padding:18px 14px 36px}.head{flex-wrap:wrap}.count{margin-left:0}}
"""
READY = {"ready": ("ready", "Ready"), "local_rebuild": ("rebuild", "Compute locally"), "new_export": ("export", "Needs export"),
         "farmer_only": ("farmer", "Farmer only")}
STATUS = {"published": "Published", "secondhand": "Secondhand", "calibrated": "Calibrated", "needs_citation": "Needs citation", "none": "No threshold"}


def rng(m, key):
    lo = min(m[d][key][0] for d in DURATIONS)
    hi = max(m[d][key][0] for d in DURATIONS)
    return f"{lo}" if lo == hi else f"{lo}–{hi}"


def threshold_text(t, unit=""):
    unit = {"C": " °C"}.get(unit, f" {unit}" if unit and unit != "%" else unit or "")
    if "by_trait" in t:
        c = t["by_trait"]["heat_class"]
        text = f"Above {c['sensitive']} / {c['moderate']} / {c['tolerant']} °C for sensitive / moderate / tolerant"
        return text + (f"; {t['general_warning']} °C general warning" if "general_warning" in t else "")
    if "by_duration" in t:
        d = t["by_duration"]
        return f"Below {d['short']} / {d['medium']} / {d['long']} mm for short / medium / long"
    if t.get("rule"):
        return t["rule"]
    if "value_range" in t:
        return f"{t['direction'].capitalize()} {t['value_range'][0]}–{t['value_range'][1]}{unit}"
    if t.get("at_temperature_c"):
        return f"At least {t['value']} h at or above {t['at_temperature_c']} °C"
    if "value" in t:
        return f"{t['direction'].capitalize()} {t['value']}{unit}"
    if t.get("status") == "needs_citation":
        return f"{t['direction'].capitalize()} a value still to be cited"
    return "—"


def section(title, sub, count, heads, rows, tail=""):
    head = "".join(f"<th>{h}</th>" for h in heads)
    body = "".join(rows)
    return (f'<section><div class="head"><div><h2>{title}</h2><p>{sub}</p></div><span class="count">{count}</span></div>'
            f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>{tail}</section>')


def tr(*cells):
    out = ""
    for c in cells:
        if isinstance(c, tuple):
            out += f'<td class="{c[0]}">{c[1]}</td>'
        else:
            out += f"<td>{c}</td>"
    return f"<tr>{out}</tr>"


def badge(v):
    cls, label = READY[v["readiness"]]
    return f'<span class="tag {cls}">{label}</span>'


def render(m, soil, traits, total_rice, n_b, n_c):
    variables = REG["variables"]
    by = lambda g, tier=None: [v for v in variables if v["group"] == g and (tier is None or v.get("tier") == tier)]

    fired = {
        "flowering_tmax_c": f"{rng(m,'tmax_33')} / {rng(m,'tmax_36')} / {rng(m,'tmax_39')}; 35 °C: {rng(m,'tmax_35')}",
        "anthesis_tmax_c": f"{rng(m,'amax_33')} / {rng(m,'amax_36')} / {rng(m,'amax_39')}",
        "pre_flowering_rainfall_mm": rng(m, "rain"),
        "pre_flowering_soil_moisture": rng(m, "sm_fifth"),
        "flowering_soil_moisture": rng(m, "sm5_fifth"),
        "flowering_tmin_c": rng(m, "cold_20"),
        "establishment_tmax_c": f"{rng(m,'shock')} (with humidity)",
        "establishment_rh_pct": f"{rng(m,'shock')} (with Tmax)",
        "soil_ph": f"{soil['below_55']} of {soil['n']}",
    }
    b_first = [tr(("name", esc(v["id"])), esc(v["default_source"]), ("thr", esc(threshold_text(v["threshold"], v.get("unit", "")))),
                  f'{STATUS[v["threshold"]["status"]]}<br><span style="color:var(--muted);font-size:13px">{esc(v["threshold"].get("citation", ""))}</span>',
                  ("fire", fired[v["id"]]), badge(v)) for v in by("B", "usable_first")]
    b_ctx = [tr(("name", esc(v["id"])), esc(v.get("unit", v.get("type", ""))), esc(v["default_source"]),
                esc(v.get("farmer_input", {}).get("question", "—")), badge(v)) for v in by("B", "context")]
    b_exp = [tr(("name", esc(v["id"])), esc(v["default_source"]), esc(threshold_text(v["threshold"])),
                ("note", esc(" ".join(v.get("caveats", [])))), badge(v)) for v in by("B", "needs_export")]

    def c_row(v):
        return tr(("name", esc(v["id"])), esc(v.get("farmer_input", {}).get("question") or v.get("default_source", "")),
                  esc(threshold_text(v["threshold"], v.get("unit", ""))), esc(", ".join(v.get("pairs_with", [])) or "—"))
    c_before = [c_row(v) for v in by("C", "before_sowing")]
    c_after = [tr(("name", esc(v["id"])), esc(v["name"]), esc(v.get("unit", v.get("type", "")))) for v in by("C", "after_harvest")]

    v_rows = sorted((v for v in by("V") if v.get("paths")), key=lambda v: -traits[v["id"]])
    v_html = [tr(("name", esc(v["id"])), esc(v["name"]), ("num", f"{traits[v['id']]:,}"),
                 ("num", f"{100 * traits[v['id']] / total_rice:.1f}%"), ("note", esc(" ".join(v.get("caveats", []))) or "—")) for v in v_rows]

    a_html = [tr(("name", esc(v["id"])), esc(v["name"]), esc(v["default_source"])) for v in by("A")]

    measured = {"warm_30": f"Fires in {rng(m,'warm_30')} of 729 districts.", "s6_mean_32": f"Fires in {rng(m,'s6_mean_32')} of 729 districts.",
                "ph_above_85": f"District pH runs {soil['min']}–{soil['max']}.",
                "heat_days_same": f"Same districts for all three durations: {'yes' if all(m[d]['same_heat'] for d in DURATIONS) else 'no'}."}
    held_html = [tr(("name", esc(h["id"])), esc(h["name"]), ("note", esc(h["reason"]) + (" " + measured[h["metric"]] if h.get("metric") else "")))
                 for h in REG["held_back"]]

    outcomes = REG["part_bc_outcomes"]
    tally = collections.Counter(x[0] for part in outcomes.values() for x in part.values())
    label = {"A": "A", "V": "V", "B": "B", "C": "C", "held": "Held back", "removed": "Removed"}
    o_rows = [tr(("name", esc(name)), page, label[o[0]], ("name", esc(o[1] or "—")), ("note", esc(o[2])))
              for page, part in (("B", outcomes["part_b"]), ("C", outcomes["part_c"])) for name, o in part.items()]
    tally_text = " · ".join(f"{label[k]} {tally[k]}" for k in ("A", "V", "B", "C", "held", "removed"))

    heat = 100 * traits["heat_class"] / total_rice
    filters = [
        ("1", "Flowering heat", "anthesis_tmax_c (the shipped filter, heat_at_anthesis), flowering_tmax_c, heat_class", "Yes"),
        ("2", "Pre-flowering drought", "pre_flowering_rainfall_mm, pre_flowering_soil_moisture, tolerance_drought, stem_class (the shipped filter, dry_before_flowering)", "Yes, as a flag"),
        ("3", "Heat + drought", "anthesis_tmax_c, flowering_soil_moisture, heat_class (the shipped filter, heat_and_drought_together)", "Yes, as a flag"),
        ("4", "Submergence", "flood_duration_days, land_type, tolerance_water_stagnation", "Farmer answer only"),
        ("5", "Salinity / sodicity", "soil_ec_dsm, soil_esp_pct, field_salinity_symptoms, tolerance_salinity", "Farmer answer only"),
        ("6", "Early-morning flowering", "Held back", "No"),
        ("7", "Photoperiod", "Held back", "No"),
        ("8", "Low light", "Held back", "No"),
        ("9", "Cold water, transplant shock", "cold_water_irrigation, establishment_tmax_c, establishment_rh_pct", "Yes"),
        ("10", "Seedling age", "seedling_age_days", "Farmer answer only"),
    ]
    f_rows = [tr(("num", a), b, ("note", esc(c)), d) for a, b, c, d in filters]

    body = f"""
<div class="intro"><p><strong>This page replaces</strong> <code>part_b_non_passport_variables.html</code> and <code>part_c_biological_variables.html</code>. The source of truth is <code>tools/rules/crops/rice/variables.json</code>.</p>
<p><strong>The four groups</strong></p><ul>
<li><strong>A:</strong> measurements we already hold (ERA5 stage features, SoilGrids, soil clusters, day length).</li>
<li><strong>V:</strong> traits of the variety, from PPV&amp;FRA records. A filter's threshold often depends on them.</li>
<li><strong>B:</strong> has a usable threshold, and its value fills itself from location, climate or soil. The farmer may correct it.</li>
<li><strong>C:</strong> no dataset can supply it, so only the farmer can. If it isn't answered, its filter doesn't run.</li></ul></div>
<div class="intro"><p><strong>How values are chosen</strong></p><ul>
<li>Soil test or measurement beats a farmer's report, which beats the dataset. Every value records where it came from.</li>
<li>A farmer's answer applies to that farm only and never changes district data.</li>
<li>A soil correction changes filter inputs only. The K = 25 soil score keeps using SoilGrids, because it needs all 20 soil features.</li>
<li>Missing means unknown: the filter reports <code>not_applicable</code>, never a pass or a default.</li></ul></div>
<div class="intro" style="border-left-color:var(--red)"><p><strong>The main limit is variety data.</strong> Filters that need a tolerance trait report <code>not_applicable</code> for most varieties: the heat filter can run for {heat:.0f}% of rice records, and the salinity and flood filters for about {100 * max(traits['tolerance_salinity'], traits['tolerance_water_stagnation']) / total_rice:.0f}% or less. The 35 °C general warning needs no trait, so it works for every variety.</p></div>
{section("B: usable first", "Districts firing = crossed in at least 40% of year × onset cases, 2021–2025, out of 729 with data. Ranges cover short, medium and long duration.", f"{len(b_first)} variables", ["Variable", "Value from", "Threshold", "Threshold source", "Districts firing", "Status"], b_first)}
{section("B: context only", "Filled automatically and correctable by the farmer. No threshold yet, so no filter uses them.", f"{len(b_ctx)} variables", ["Variable", "Unit", "Value from", "Farmer can answer", "Status"], b_ctx)}
{section("B: needs a new Earth Engine export", "The project is in restricted mode, so these wait.", f"{len(b_exp)} variables", ["Variable", "Value from", "Threshold", "Notes", "Status"], b_exp)}
{section("C: asked before sowing", "These drive filters. Farmers can also correct soil_ph and the soil texture variables above.", f"{len(c_before)} variables", ["Variable", "Question or calculation", "Filter use", "Paired with"], c_before)}
{section("C: reported after harvest", "Never a filter. Used later to adjust rules for a named variety with the Aᵥ formula.", f"{len(c_after)} variables", ["Variable", "Meaning", "Unit"], c_after)}
{section("V: variety traits", f"Filled records out of {total_rice:,} rice records.", f"{len(v_html)} traits", ["Trait", "Meaning", "Records", "Share", "Notes"], v_html)}
{section("A: what we already hold", "B variables read these; they are not repeated.", f"{len(a_html)} datasets", ["Id", "What", "Where"], a_html)}
{section("Held back", "Kept on record, not used, each for the reason given.", f"{len(held_html)} variables", ["Id", "What", "Why"], held_html)}
{section("How the 10 biological filters are covered", "From paddy_biological_filters_complete.html.", "10 filters", ["#", "Filter", "Variables", "First version?"], f_rows)}
<section><div class="head"><div><h2>Where every Part B and Part C row went</h2><p>{tally_text}</p></div><span class="count">{n_b + n_c} rows</span></div>
<details><summary>Show all rows</summary><div class="scroll"><table><thead><tr><th>Old row</th><th>Part</th><th>Outcome</th><th>Now</th><th>Reason</th></tr></thead><tbody>{"".join(o_rows)}</tbody></table></div></details></section>
<footer>Built by docs/build_variable_schema.py. Numbers are measured on era5/stage_features_soi, era5/weekly_soi and soil/global_clusters. Thresholds marked Secondhand or Calibrated have not been reviewed by an agronomist. Weekly data limits flowering_tmin_c and the establishment variables to weekly extremes.</footer>"""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>VARTA Seeds - Variable schema for rice filters</title><style>{CSS}</style></head>
<body><header><div class="wrap"><p class="eyebrow">VARTA Seeds schema</p><h1>Variables for the rice filters</h1>
<p class="sub">The final list the rule engine will use: what we hold, what the variety tells us, what fills itself, and what only a farmer can tell us.</p></div></header>
<main class="wrap">{body}</main></body></html>
"""


def main():
    rice = load_rice()
    n_b, n_c = check(rice)
    m = measure_climate()
    soil = measure_soil()
    traits = measure_traits(rice)
    out = ROOT / "docs/variable_schema.html"
    out.write_text(render(m, soil, traits, len(rice), n_b, n_c), encoding="utf-8", newline="\n")
    print(f"checks ok: {n_b} + {n_c} rows have outcomes; {len(REG['variables'])} variables, {len(REG['held_back'])} held back")
    for d in DURATIONS:
        print(d, {k: v for k, v in m[d].items() if k != "medians"})
    print("soil", {k: v for k, v in soil.items() if k != "values"})
    print("traits", traits, "of", len(rice))
    print("wrote", out)


if __name__ == "__main__":
    main()
