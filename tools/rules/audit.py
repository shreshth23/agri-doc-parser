"""
Run every signal over every district and report what it actually does on the
data — before a threshold is trusted or a rule is shipped.

For each location signal (once per argument set listed under its "audit" key):
  - how many districts it could be measured for, and how many it could not
  - the spread of its value across districts (min / p20 / median / p80 / max)
  - whether it discriminates at all (the same value everywhere is flagged)

For each variable those signals read:
  - coverage: the share of district x year x offset rows that have a value
  - row-level percentiles — this is where a "driest fifth" cut-off comes from

No MongoDB and no Earth Engine: it reads the same local stage-feature CSVs the
scoring dashboard does.

Usage:
    python -m tools.rules.audit --crop rice_short_kharif
    python -m tools.rules.audit --crop rice_medium_kharif --target-window 5 --out era5/rule_audit/medium.json
    python -m tools.rules.audit --crop rice_short_kharif --signal pre_flowering_dry_share
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

from tools.era5.climate_similarity import discover_years
from tools.era5.crop_config import load_config
from tools.era5.district_suitability import all_districts

from .catalog import get_catalog
from .engine import evaluate_signal
from .frame import build_frame

CROPS_DIR = Path(__file__).resolve().parents[1] / "era5" / "crops"


def percentile(sorted_values: list[float], q: float) -> float:
    """Linear-interpolated percentile of an already sorted list (q in 0..1)."""
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def spread(values: list) -> dict | None:
    nums = sorted(float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool))
    if not nums:
        return None
    return {"min": nums[0], "p05": percentile(nums, 0.05), "p20": percentile(nums, 0.20),
            "median": percentile(nums, 0.50), "p80": percentile(nums, 0.80),
            "p95": percentile(nums, 0.95), "max": nums[-1]}


def run_audit(crop_id: str, target_window: int = 5, only_signal: str | None = None) -> dict:
    config = load_config(CROPS_DIR / f"{crop_id}.json")
    catalog = get_catalog(config.crop)   # common/ + crops/<this crop>/
    with contextlib.redirect_stdout(io.StringIO()):   # the CSV loader prints one line per file
        years = discover_years(config)[-target_window:]
        districts = sorted(all_districts(years, config))

    signals = [s for s in catalog.signals.values()
               if s.get("side", "location") == "location" and only_signal in (None, s["id"])]
    needed = sorted({v for s in signals for v in s["needs"]})

    frames = {}
    with contextlib.redirect_stdout(io.StringIO()):
        for district in districts:
            frame = build_frame(district, years, config, catalog=catalog, available_years=set(years))
            frame.ensure(needed)
            frames[district] = frame

    variables = []
    for var in needed:
        values = [row.get(var) for frame in frames.values() for row in frame.rows]
        present = [v for v in values if v is not None]
        source = catalog.source_of(var, config)
        variables.append({
            "variable": var, "source": source.id if source else None,
            "rows": len(values), "rows_with_value": len(present),
            "coverage_pct": round(100 * len(present) / len(values), 2) if values else 0.0,
            "spread": spread(present),
        })

    results = []
    for signal in signals:
        for args in (signal.get("audit") or [{}]):
            outcomes = {d: evaluate_signal(signal, rows=frame.rows, args=args) for d, frame in frames.items()}
            values = [o["value"] for o in outcomes.values() if o["status"] == "ok"]
            unknown = sorted(d for d, o in outcomes.items() if o["status"] != "ok")
            distinct = {round(v, 6) if isinstance(v, float) else v for v in values}
            results.append({
                "signal": signal["id"], "args": args, "unit": signal.get("unit"),
                "districts": len(outcomes), "measured": len(values), "unknown": len(unknown),
                "unknown_districts": unknown[:20],
                "spread": spread(values),
                "discriminates": len(distinct) > 1,
                "share_zero": round(sum(1 for v in values if v == 0) / len(values), 4) if values else None,
            })
    return {"crop": crop_id, "years": years, "districts": len(districts), "variables": variables, "signals": results}


def _fmt(x) -> str:
    return "-" if x is None else f"{x:.3g}" if isinstance(x, float) else str(x)


def print_report(report: dict) -> None:
    print(f"\nSignal audit  {report['crop']}  years {report['years'][0]}-{report['years'][-1]}  "
          f"{report['districts']} districts\n")
    print("Variables read by signals (row level: district x year x onset offset)")
    print(f"  {'variable':32s} {'source':12s} {'coverage':>9s}  {'p05':>8s} {'p20':>8s} {'median':>8s} {'p80':>8s} {'p95':>8s}")
    for v in report["variables"]:
        s = v["spread"] or {}
        print(f"  {v['variable']:32s} {str(v['source']):12s} {v['coverage_pct']:8.1f}%  "
              + " ".join(f"{_fmt(s.get(k)):>8s}" for k in ("p05", "p20", "median", "p80", "p95")))
    print("\nSignals (district level)")
    print(f"  {'signal':30s} {'args':30s} {'measured':>8s} {'unknown':>7s}  {'min':>7s} {'p20':>7s} {'median':>7s} {'p80':>7s} {'max':>7s}")
    for r in report["signals"]:
        s = r["spread"] or {}
        args = json.dumps(r["args"], separators=(",", ":")) if r["args"] else ""
        note = "" if r["discriminates"] else "   <- same value everywhere"
        print(f"  {r['signal']:30s} {args[:30]:30s} {r['measured']:8d} {r['unknown']:7d}  "
              + " ".join(f"{_fmt(s.get(k)):>7s}" for k in ("min", "p20", "median", "p80", "max")) + note)
    flagged = [r for r in report["signals"] if not r["discriminates"] or r["measured"] == 0]
    print(f"\n{len(flagged)} signal run(s) need attention (never measurable, or the same value for every district)."
          if flagged else "\nEvery signal was measurable somewhere and varies across districts.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit every rule signal against the local stage features")
    parser.add_argument("--crop", required=True, help="Crop config id, e.g. rice_short_kharif")
    parser.add_argument("--target-window", type=int, default=5,
                        help="Most recent N years of available data (same default as the scoring dashboard)")
    parser.add_argument("--signal", default=None, help="Only this signal id")
    parser.add_argument("--out", default=None, help="Also write the full report as JSON to this path")
    args = parser.parse_args()

    if not (CROPS_DIR / f"{args.crop}.json").exists():
        print(f"ERROR: no crop config {args.crop!r} in {CROPS_DIR}")
        return 1
    report = run_audit(args.crop, args.target_window, args.signal)
    print_report(report)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Report written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
