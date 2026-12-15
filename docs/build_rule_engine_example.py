"""Write docs/rule_engine_example.html: one district followed through the
heat_at_anthesis filter, step by step, with the JSON links that say where each
piece of data comes from. Every number comes from the real engine and files.

Run from the repo root:  python docs/build_rule_engine_example.py
Needs era5/stage_features_soi, era5/anthesis_soi and era5/morning_soi.
"""

import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.era5.crop_config import load_config  # noqa: E402
from tools.era5.district_suitability import discover_years  # noqa: E402
from tools.era5.export_morning import BANDS, MORNING_DIR  # noqa: E402
from tools.rules import engine as E  # noqa: E402
from tools.rules.catalog import get_catalog  # noqa: E402
from tools.rules.frame import build_frame  # noqa: E402

DISTRICT = "Bathinda"
DURATION = "medium"
CLASSES = ("sensitive", "moderate", "tolerant")
RULE = "heat_at_anthesis"
HEAT = "agronomic_attributes.tolerance_heat"
DEFAULT_ROW = (2025, 0)
RULES_DIR = ROOT / "tools/rules"
FILES = {
    "rule": "crops/rice/definitions/heat_at_anthesis.json",
    "attribute": "common/attributes/heat_class.json",
    "sig_share": "crops/rice/signals/anthesis_tmax_exceed_share.json",
    "sig_peak": "crops/rice/signals/anthesis_tmax_peak.json",
    "sig_day": "crops/rice/signals/flowering_tmax_exceed_share.json",
    "src_anthesis": "crops/rice/sources/era5_anthesis.json",
    "src_stage": "common/sources/era5_stage.json",
    "card": "crops/rice/evidence/rice__heat__anthesis_sterility__001.json",
}


def stage1_start(year, onset_week):
    """Same date rule as tools/era5/build_anthesis.py; onset week already includes the offset."""
    return date(year, 1, 1) + timedelta(days=(onset_week - 1) * 7)


def main():
    config = load_config(ROOT / f"tools/era5/crops/rice_{DURATION}_kharif.json")
    catalog = get_catalog("rice")
    rule = catalog.rules[RULE]
    stage_years = discover_years(config)
    manifest = json.loads((ROOT / "era5/anthesis_soi/manifest.json").read_text(encoding="utf-8"))
    years = sorted(int(y) for y in manifest["rows_with_value"])
    assert years == stage_years[-len(years):], (years, stage_years)

    frame = build_frame(DISTRICT, years, config, catalog=catalog, available_years=set(stage_years))
    frame.ensure(["s5_anthesis_tmax_C"])
    s5 = config.stage_by_slug["s5"]
    window = manifest["window_columns"]
    rows = sorted(frame.rows, key=lambda r: (r["year"], r["onset_offset"]))
    code = str(int(float(rows[0]["ADM2_CODE"])))
    state = rows[0].get("ADM1_NAME", "")

    # Hourly readings on the flowering dates of every row, to show where each value comes from.
    hourly = {}
    for year in years:
        with open(MORNING_DIR / f"ERA5_morning_{year}.csv", encoding="utf-8") as f:
            for m in csv.DictReader(f):
                if m["ADM2_CODE"] and str(int(float(m["ADM2_CODE"]))) == code:
                    hourly[m["date"]] = [round(float(m[b]), 3) if m[b] else None for b in BANDS]

    out_rows = []
    for r in rows:
        year, offset, week = int(r["year"]), int(r["onset_offset"]), int(float(r["monsoon_onset_week"]))
        start = stage1_start(year, week)
        days = [start + timedelta(days=d) for d in range(s5.day_start, s5.day_end + 1)]
        readings = [{"date": d.isoformat(), "t": hourly.get(d.isoformat())} for d in days]
        best = max(((day["t"][BANDS.index(b)], day["date"], b) for day in readings if day["t"]
                    for b in window if day["t"][BANDS.index(b)] is not None))
        assert abs(best[0] - r["s5_anthesis_tmax_C"]) < 0.01, (year, offset, best, r["s5_anthesis_tmax_C"])
        out_rows.append({
            "year": year, "offset": offset, "week": week, "start": start.isoformat(),
            "f0": days[0].isoformat(), "f1": days[-1].isoformat(),
            "m": round(r["s5_anthesis_tmax_C"], 3), "d": round(float(r["s5_temp_max_C"]), 3),
            "file": f"anthesis_{year}_{DURATION}_rice_on{offset}.csv",
            "stageFile": f"era5_stage_features_{year}_{DURATION}_rice_on{offset}.csv",
            "best": {"t": round(best[0], 3), "date": best[1], "band": best[2]},
            "days": readings,
        })

    classes = {}
    for cls in CLASSES:
        res = E.evaluate_rule(rule, crop="rice", traits={HEAT: cls}, vectors=frame, catalog=catalog, config=config)
        classes[cls] = {
            "status": res["status"], "reason": res["reason"], "values": res["values"], "inputs": res["inputs"],
            "signals": [{k: s[k] for k in ("as", "signal", "value", "used", "total", "optional", "sources")} for s in res["signals"]],
            "evidence": res["evidence"]["signals"],
        }
    no_trait = E.evaluate_rule(rule, crop="rice", traits={}, vectors=frame, catalog=catalog, config=config)

    data = {
        "district": DISTRICT, "state": state, "code": code, "duration": DURATION, "total": config.total_days,
        "s5": [s5.day_start, s5.day_end], "s5name": s5.name, "years": years, "stageYears": stage_years,
        "bands": BANDS, "window": window, "rows": out_rows, "defaultRow": list(DEFAULT_ROW),
        "limits": rule["params"]["limit_by_class"], "minShare": rule["params"]["min_share_of_vectors"],
        "classes": classes, "noTrait": {"status": no_trait["status"], "reason": no_trait["reason"]},
        "card": catalog.cards[rule["card"]],
        "files": {k: [v, (RULES_DIR / v).read_text(encoding="utf-8").strip()] for k, v in FILES.items()},
        "loaded": sorted(str(p.relative_to(RULES_DIR)).replace("\\", "/") for scope in ("common", "crops")
                         for p in (RULES_DIR / scope).rglob("*.json")),
    }
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    template = Path(__file__).with_name("rule_engine_example_template.html").read_text(encoding="utf-8")
    out = ROOT / "docs/rule_engine_example.html"
    out.write_text(template.replace("__DATA__", payload), encoding="utf-8", newline="\n")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")
    for cls in CLASSES:
        c = classes[cls]
        print(cls, c["status"], {s["as"]: (s["value"], s["used"], s["total"]) for s in c["signals"]})


if __name__ == "__main__":
    main()
