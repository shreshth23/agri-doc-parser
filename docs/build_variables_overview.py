"""Write docs/variables_overview.html: the final rice filter variables, drawn.

Run from the repo root:  python docs/build_variables_overview.py

Reads tools/rules/crops/rice/variables.json, runs the same checks as
build_variable_schema.py, measures the data, and embeds the result in one
standalone page (no network needed).
"""

import csv
import json
import math
from pathlib import Path

import build_variable_schema as schema

ROOT = schema.ROOT
TEMPLATE = Path(__file__).with_name("variables_overview_template.html")

FIRING = [
    ("amax_33", "Flowering hours above 33 °C", "The shipped filter, sensitive varieties"),
    ("amax_36", "Flowering hours above 36 °C", "The shipped filter, moderate varieties"),
    ("amax_39", "Flowering hours above 39 °C", "The shipped filter, tolerant varieties"),
    ("tmax_33", "Flowering Tmax above 33 °C", "Heat limit for sensitive varieties"),
    ("tmax_35", "Flowering Tmax above 35 °C", "General warning, any variety"),
    ("tmax_36", "Flowering Tmax above 36 °C", "Heat limit for moderate varieties"),
    ("tmax_39", "Flowering Tmax above 39 °C", "Heat limit for tolerant varieties"),
    ("rain", "Pre-flowering rain below cut-off", "Our driest-fifth cut-off"),
    ("sm_fifth", "Pre-flowering soil moisture in driest fifth", "Our calibration, not a published limit"),
    ("cold_20", "Flowering night below 20 °C", "One cold night marks the whole window"),
    ("shock", "Establishment above 36 °C and below 45% humidity", "Both must hold"),
]

FILTERS = [
    ("1", "Flowering heat", "Yes", ["anthesis_tmax_c", "flowering_tmax_c", "heat_hours_at_anthesis", "sowing_date", "heat_class", "flowering_day"]),
    ("2", "Pre-flowering drought", "Yes, as a flag", ["pre_flowering_rainfall_mm", "pre_flowering_soil_moisture", "sowing_date", "tolerance_drought", "stem_class"]),
    ("3", "Heat + drought together", "Yes, as a flag", ["flowering_tmax_c", "pre_flowering_soil_moisture", "sowing_date", "heat_class", "tolerance_drought"]),
    ("4", "Submergence", "Farmer answer only", ["flood_hazard_class", "flood_duration_days", "land_type", "tolerance_water_stagnation", "stem_class"]),
    ("5", "Salinity and sodicity", "Farmer answer only", ["soil_ec_dsm", "soil_esp_pct", "field_salinity_symptoms", "land_type", "tolerance_salinity"]),
    ("9", "Cold water and transplant shock", "Yes", ["establishment_tmax_c", "establishment_rh_pct", "cold_water_irrigation", "irrigation_water_source", "establishment_method", "transplanting_date"]),
    ("10", "Seedling age", "Farmer answer only", ["seedling_age_days", "nursery_sowing_date", "transplanting_date", "establishment_method", "maturity"]),
    ("+", "Other checks", "Flags", ["flowering_tmin_c", "soil_ph", "water_regime", "soil_fertility_class", "soil_npk", "local_pest_disease", "frost_or_cold_risk", "tolerance_frost", "irrigation", "soil_fertility", "pest_disease_resistance"]),
]

STATUS_LABEL = {"ready": "Ready", "local_rebuild": "Compute locally", "new_export": "Needs export", "farmer_only": "Farmer only"}
TIER_LABEL = {"usable_first": "Usable first", "context": "Context only", "needs_export": "Needs export",
              "before_sowing": "Before sowing", "after_harvest": "After harvest"}


def histogram(values, bins=22):
    """Counts over a rounded axis; values outside the 1st-99th percentile land in the end bins."""
    v = sorted(values)
    lo, hi = v[int(0.01 * (len(v) - 1))], v[int(0.99 * (len(v) - 1))]
    raw = (hi - lo) / bins or 1
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    n = math.ceil((hi - start) / step) or 1
    counts = [0] * n
    for x in v:
        counts[min(n - 1, max(0, int((x - start) / step)))] += 1
    return {"start": round(start, 6), "step": round(step, 6), "counts": counts, "n": len(v), "median": round(v[len(v) // 2], 3)}


def worked_example(name="Bathinda"):
    cases = []
    for y in schema.YEARS:
        for o in (0, 1, 2):
            path = ROOT / f"era5/stage_features_soi/era5_stage_features_{y}_medium_rice_on{o}.csv"
            with open(path, encoding="utf-8") as f:
                cases += [schema.num(r["s5_temp_max_C"]) for r in csv.DictReader(f) if r["ADM2_NAME"] == name]
    cases = [c for c in cases if c is not None]
    assert len(cases) >= 3, name
    return {"district": name, "cases": len(cases), "shares": {t: round(sum(c > t for c in cases) / len(cases), 3) for t in (33, 36, 39)}}


def main():
    rice = schema.load_rice()
    n_b, n_c = schema.check(rice)
    measured = schema.measure_climate()
    soil = schema.measure_soil()
    traits = schema.measure_traits(rice)

    variables = []
    for v in schema.REG["variables"]:
        assert v.get("description"), f"{v['id']}: no description"
        t = v.get("threshold")
        variables.append({
            "id": v["id"], "group": v["group"], "name": v["name"], "description": v["description"],
            "unit": v.get("unit") or "", "tier": TIER_LABEL.get(v.get("tier"), ""),
            "source": v.get("default_source") or " or ".join(v.get("paths", [])),
            "threshold": schema.threshold_text(t, v.get("unit", "")) if t else "—",
            "basis": schema.STATUS.get(t["status"], "") if t else "",
            "citation": t.get("citation", "") if t else "",
            "question": (v.get("farmer_input") or {}).get("question", ""),
            "status": STATUS_LABEL[v["readiness"]],
            "records": traits.get(v["id"]),
        })
    known = {v["id"] for v in variables}
    for f in FILTERS:
        missing = set(f[3]) - known
        assert not missing, f"filter {f[0]}: {missing}"

    durations = {}
    for d in schema.DURATIONS:
        m = measured[d]
        cfg = json.loads((ROOT / f"tools/era5/crops/rice_{d}_kharif.json").read_text(encoding="utf-8"))
        durations[d] = {
            "total": cfg["total_days"],
            "stages": [{"slug": s["slug"], "name": s["name"], "start": s["day_start"], "end": s["day_end"]} for s in cfg["stages"]],
            "firing": {k: m[k][0] for k, _, _ in FIRING},
            "smCut": m["sm_cut"],
            "hist": {k: histogram(v) for k, v in m["medians"].items()},
        }
    data = {
        "variables": variables,
        "heldBack": schema.REG["held_back"],
        "firingRows": [{"key": k, "label": a, "note": b} for k, a, b in FIRING],
        "filters": [{"num": a, "name": b, "first": c, "vars": d} for a, b, c, d in FILTERS],
        "durations": durations,
        "soil": {"hist": histogram(soil["values"]), "below55": soil["below_55"], "n": soil["n"], "min": soil["min"], "max": soil["max"]},
        "totalRice": len(rice),
        "example": worked_example(),
        "oldRows": n_b + n_c,
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out = ROOT / "docs/variables_overview.html"
    out.write_text(TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", payload), encoding="utf-8", newline="\n")
    print("wrote", out, f"{out.stat().st_size // 1024} KB;", len(variables), "variables; example", data["example"])


if __name__ == "__main__":
    main()
