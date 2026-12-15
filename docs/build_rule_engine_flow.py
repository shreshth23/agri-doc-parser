"""Write docs/rule_engine_flow.html: how the rule engine works and how a filter is
applied, with every example and count produced by the real engine on real data.

Run from the repo root:  python docs/build_rule_engine_flow.py
Needs era5/anthesis_soi and era5/morning_soi (tools/era5/export_morning.py, build_anthesis.py).
"""

import collections
import csv
import json
import statistics as st
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.era5.crop_config import load_config  # noqa: E402
from tools.era5.district_suitability import all_districts, discover_years  # noqa: E402
from tools.era5.export_morning import BANDS, MORNING_DIR  # noqa: E402
from tools.rules import engine as E  # noqa: E402
from tools.rules.catalog import get_catalog  # noqa: E402
from tools.rules.frame import build_frame  # noqa: E402

YEARS = list(range(2021, 2026))
DURATIONS = ("short", "medium", "long")
CLASSES = ("sensitive", "moderate", "tolerant")
RULE = "heat_at_anthesis"
HEAT = "agronomic_attributes.tolerance_heat"
EXAMPLE = "Bathinda"
RULES_DIR = ROOT / "tools/rules/crops/rice"


def run_engine():
    catalog = get_catalog("rice")
    rule = catalog.rules[RULE]
    out, cases_by_name = {}, {}
    statuses = collections.Counter()
    for dur in DURATIONS:
        config = load_config(ROOT / f"tools/era5/crops/rice_{dur}_kharif.json")
        available = set(discover_years(config))
        counts = {c: collections.Counter() for c in CLASSES}
        for name in sorted(all_districts(YEARS, config)):
            frame = build_frame(name, YEARS, config, catalog=catalog, available_years=available)
            frame.ensure(["s5_anthesis_tmax_C", "s5_temp_max_C"])
            rows = sorted(frame.rows, key=lambda r: (r.get("year"), r.get("onset_offset")))
            entry = {"m": [r.get("s5_anthesis_tmax_C") for r in rows], "d": [r.get("s5_temp_max_C") for r in rows],
                     "cases": [[int(float(r["year"])), int(float(r["onset_offset"]))] for r in rows], "res": {}}
            entry["m"] = [None if v is None else round(v, 1) for v in entry["m"]]
            entry["d"] = [None if v is None else round(v, 1) for v in entry["d"]]
            state = rows[0].get("ADM1_NAME", "") if rows else ""
            for cls in CLASSES:
                res = E.evaluate_rule(rule, crop="rice", traits={HEAT: cls}, vectors=frame, catalog=catalog, config=config)
                sig = {s["signal_id"]: s for s in res["evidence"]["signals"]}
                entry["res"][cls] = {"status": res["status"], "reason": res["reason"],
                                     "morning": sig["sig_01"]["value"], "day": sig["sig_02"]["value"],
                                     "a1": sig["sig_01"]["active"], "a2": sig["sig_02"]["active"]}
                counts[cls][res["status"]] += 1
                counts[cls]["day_active"] += sig["sig_02"]["active"] is True
                counts[cls]["escape"] += sig["sig_01"]["active"] is False and sig["sig_02"]["active"] is True
                statuses[res["status"]] += 1
            cases_by_name.setdefault(name, {"state": state, "by": {}})["by"][dur] = entry
        out[dur] = {"counts": {c: dict(v) for c, v in counts.items()}, "total": config.total_days,
                    "s5": [config.stage_by_slug["s5"].day_start, config.stage_by_slug["s5"].day_end]}
    # No trait: what the engine says, from the same code path.
    config = load_config(ROOT / "tools/era5/crops/rice_medium_kharif.json")
    frame = build_frame(EXAMPLE, YEARS, config, catalog=catalog, available_years=set(discover_years(config)))
    no_trait = E.evaluate_rule(rule, crop="rice", traits={}, vectors=frame, catalog=catalog, config=config)
    return out, cases_by_name, no_trait, catalog, statuses


def example_profile():
    """Mean of each reading across the example district's flowering dates (medium rice)."""
    cfg = json.loads((ROOT / "tools/era5/crops/rice_medium_kharif.json").read_text(encoding="utf-8"))
    s5 = next(s for s in cfg["stages"] if s["slug"] == "s5")
    sums = {b: [] for b in BANDS}
    for year in YEARS:
        days, code = set(), None
        for offset in (0, 1, 2):
            with open(ROOT / f"era5/stage_features_soi/era5_stage_features_{year}_medium_rice_on{offset}.csv", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if r["ADM2_NAME"] == EXAMPLE:
                        code = str(int(float(r["ADM2_CODE"])))
                        one = date(year, 1, 1) + timedelta(days=(int(float(r["monsoon_onset_week"])) - 1) * 7)
                        days |= {one + timedelta(days=d) for d in range(s5["day_start"], s5["day_end"] + 1)}
        with open(MORNING_DIR / f"ERA5_morning_{year}.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["ADM2_CODE"] and str(int(float(r["ADM2_CODE"]))) == code and date.fromisoformat(r["date"]) in days:
                    for b in BANDS:
                        if r.get(b):
                            sums[b].append(float(r[b]))
    return [{"band": b, "label": f"{b[2:4]}:{b[4:]}", "mean": round(st.mean(v), 1)} for b, v in sums.items()]


def read_file(rel):
    return (RULES_DIR / rel).read_text(encoding="utf-8").strip()


def main():
    durations, districts, no_trait, catalog, statuses = run_engine()
    rule = catalog.rules[RULE]
    card = catalog.cards[rule["card"]]
    data = {
        "durations": durations, "districts": districts, "example": EXAMPLE, "profile": example_profile(),
        "limits": rule["params"]["limit_by_class"], "minShare": rule["params"]["min_share_of_vectors"],
        "card": card, "noTrait": {"status": no_trait["status"], "reason": no_trait["reason"], "questions": no_trait["evidence"]["questions"]},
        "manifest": json.loads((ROOT / "era5/anthesis_soi/manifest.json").read_text(encoding="utf-8")),
        "files": {
            "Data source": ("sources/era5_anthesis.json", read_file("sources/era5_anthesis.json")),
            "Signal": ("signals/anthesis_tmax_exceed_share.json", read_file("signals/anthesis_tmax_exceed_share.json")),
            "Rule": ("definitions/heat_at_anthesis.json", read_file("definitions/heat_at_anthesis.json")),
            "Evidence card": ("evidence/rice__heat__anthesis_sterility__001.json", read_file("evidence/rice__heat__anthesis_sterility__001.json")),
        },
    }
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    template = Path(__file__).with_name("rule_engine_flow_template.html").read_text(encoding="utf-8")
    out = ROOT / "docs/rule_engine_flow.html"
    out.write_text(template.replace("__DATA__", payload), encoding="utf-8", newline="\n")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB), {len(districts)} districts")
    print("engine statuses:", dict(statuses))
    for d in DURATIONS:
        print(d, durations[d]["counts"])


if __name__ == "__main__":
    main()
