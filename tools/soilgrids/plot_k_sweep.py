"""
Plot the K sweep written by fit_global_full.py --sweep-out into ONE standalone HTML
page (inline SVG, no matplotlib / no internet needed). Stdlib only; needs
fit_global_full.py in the same folder (reuses its CSV reader and summary logic).

Usage:
    python plot_k_sweep.py rice_short_kharif_k_sweep.csv [--current-k 25] [--sat-threshold 1.0] [--out k_sweep.html]

Six small charts against K, one measure each (no shared/dual axes):
    inertia (elbow marked) · % variance explained (saturation marked) · gain per sweep step
    (threshold line) · Calinski-Harabasz · Davies-Bouldin · sampled silhouette
The currently used K is drawn as a dashed line on every chart; a full table follows.
"""

from __future__ import annotations

import argparse
import html
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fit_global_full import read_sweep, summarize_sweep  # noqa: E402

W, H = 460, 250
ML, MR, MT, MB = 64, 16, 14, 40


def nice_ticks(lo, hi, n=5):
    """Round tick positions (1/2/2.5/5 x 10^n) covering [lo, hi]."""
    if hi == lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    ticks, t = [], start
    while t <= hi + step * 1e-9:
        if t >= lo - step * 1e-9:
            ticks.append(t)
        t += step
    return ticks, step


def fmt(v):
    a = abs(v)
    if a >= 1e9:
        return f"{v/1e9:.3g}B"
    if a >= 1e6:
        return f"{v/1e6:.3g}M"
    if a >= 1e3:
        return f"{v/1e3:.3g}k"
    if a >= 10 or v == 0:
        return f"{v:.0f}"
    return f"{v:.2g}"


def chart(title, subtitle, ks, ys, marks=(), hline=None, unit=""):
    """marks: list of (k, label, css_class) vertical reference lines; hline: (y, label)."""
    pts = [(k, y) for k, y in zip(ks, ys) if y is not None]
    if not pts:
        return ""
    xs = [k for k, _ in pts]
    vals = [y for _, y in pts] + ([hline[0]] if hline else [])
    ylo, yhi = min(vals), max(vals)
    pad = (yhi - ylo) * 0.06 or abs(yhi) * 0.06 or 1
    ylo, yhi = ylo - pad, yhi + pad
    yt, _ = nice_ticks(ylo, yhi)
    ylo, yhi = min(ylo, yt[0]), max(yhi, yt[-1])
    xlo, xhi = min(ks + [m[0] for m in marks]), max(ks + [m[0] for m in marks])
    xt, _ = nice_ticks(xlo, xhi, 6)

    def sx(k):
        return ML + (k - xlo) / ((xhi - xlo) or 1) * (W - ML - MR)

    def sy(y):
        return MT + (yhi - y) / ((yhi - ylo) or 1) * (H - MT - MB)

    g = []
    for t in yt:
        if ylo <= t <= yhi:
            g.append(f'<line class="grid" x1="{ML}" x2="{W-MR}" y1="{sy(t):.1f}" y2="{sy(t):.1f}"/>'
                     f'<text class="tick" x="{ML-6}" y="{sy(t)+4:.1f}" text-anchor="end">{fmt(t)}</text>')
    for t in xt:
        if xlo <= t <= xhi:
            g.append(f'<text class="tick" x="{sx(t):.1f}" y="{H-MB+16}" text-anchor="middle">{fmt(t)}</text>')
    g.append(f'<line class="axis" x1="{ML}" x2="{W-MR}" y1="{H-MB}" y2="{H-MB}"/>')
    g.append(f'<text class="axlabel" x="{(ML+W-MR)/2:.1f}" y="{H-6}" text-anchor="middle">K (clusters)</text>')
    if hline:
        g.append(f'<line class="ref thr" x1="{ML}" x2="{W-MR}" y1="{sy(hline[0]):.1f}" y2="{sy(hline[0]):.1f}"/>'
                 f'<text class="reflabel" x="{ML+4}" y="{sy(hline[0])-5:.1f}" text-anchor="start">{html.escape(hline[1])}</text>')
    for i, (k, label, cls) in enumerate(marks):
        x = sx(k)
        anchor = "start" if x < W - 120 else "end"
        dx = 4 if anchor == "start" else -4
        g.append(f'<line class="ref {cls}" x1="{x:.1f}" x2="{x:.1f}" y1="{MT}" y2="{H-MB}"/>'
                 f'<text class="reflabel {cls}" x="{x+dx:.1f}" y="{MT+12+14*i}" text-anchor="{anchor}">{html.escape(label)}</text>')
    path = " ".join(f"{'M' if i == 0 else 'L'}{sx(k):.1f},{sy(y):.1f}" for i, (k, y) in enumerate(pts))
    g.append(f'<path class="series" d="{path}"/>')
    for k, y in pts:
        g.append(f'<g class="pt"><circle class="hit" cx="{sx(k):.1f}" cy="{sy(y):.1f}" r="9"/>'
                 f'<circle class="dot" cx="{sx(k):.1f}" cy="{sy(y):.1f}" r="3.5"/>'
                 f'<title>K = {k}\n{html.escape(title)}: {y:,.4g}{unit}</title></g>')
    return (f'<figure><figcaption><b>{html.escape(title)}</b><span>{html.escape(subtitle)}</span></figcaption>'
            f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)} vs K">{"".join(g)}</svg></figure>')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sweep_csv")
    ap.add_argument("--current-k", type=int, default=25, help="K in use today, drawn on every chart (0 = none).")
    ap.add_argument("--sat-threshold", type=float, default=1.0)
    ap.add_argument("--out", help="Output HTML (default: <csv name>.html)")
    args = ap.parse_args()

    res = summarize_sweep(read_sweep(args.sweep_csv), args.sat_threshold)
    rows = res["table"]
    if not rows:
        sys.exit(f"No rows in {args.sweep_csv}")
    ks = [r["k"] for r in rows]
    cur = [(args.current_k, f"current K={args.current_k}", "cur")] if args.current_k else []
    elbow = [(res["elbow_k"], f"elbow K={res['elbow_k']}", "pick")] if res.get("elbow_k") else []
    sat = [(res["saturation_k"], f"saturation K={res['saturation_k']}", "pick")] if res.get("saturation_k") else []

    charts = [
        chart("Inertia", "within-cluster sum of squares · lower is tighter", ks, [r["inertia"] for r in rows],
              elbow + cur),
        chart("Variance explained", "% of total spread captured by the clusters", ks,
              [r["var_explained_pct"] for r in rows], sat + cur, unit="%"),
        chart("Gain per sweep step", "extra % variance explained vs the previous K", ks,
              [r["gain_pp_step"] for r in rows], sat + cur,
              hline=(args.sat_threshold, f"threshold {args.sat_threshold:g} pp"), unit=" pp"),
        chart("Calinski–Harabasz", "higher = better separated (sampled)", ks,
              [r["calinski_harabasz"] for r in rows], cur),
        chart("Davies–Bouldin", "lower = better separated (sampled)", ks, [r["davies_bouldin"] for r in rows], cur),
        chart("Silhouette", "sampled · ~0.2 means soils form a continuum", ks,
              [r["silhouette_sampled"] for r in rows], cur),
    ]

    picks = [("Elbow (kneedle on inertia)", res.get("elbow_k")),
             (f"Saturation (gain < {args.sat_threshold:g} pp per step)", res.get("saturation_k")),
             ("Best Calinski-Harabasz", res.get("best_calinski_harabasz_k")),
             ("Best Davies-Bouldin", res.get("best_davies_bouldin_k")),
             ("Best silhouette", res.get("best_silhouette_k"))]
    tiles = "".join(f'<div class="tile"><span>{html.escape(l)}</span><b>{"—" if v is None else v}</b></div>'
                    for l, v in picks)
    cols = ["k", "var_explained_pct", "gain_pp_step", "gain_pp_per_cluster", "inertia", "calinski_harabasz",
            "davies_bouldin", "silhouette_sampled", "fit_seconds"]
    head = "".join(f"<th>{c}</th>" for c in cols)
    body = "".join(
        f'<tr class="{"cur" if r["k"] == args.current_k else ""}">' +
        "".join(f"<td>{'' if r.get(c) is None else (f'{r[c]:,.4g}' if isinstance(r[c], float) else r[c])}</td>"
                for c in cols) + "</tr>" for r in rows)

    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Soil K Sweep</title>
<style>
:root {{ --bg:#f6f6f3; --surface:#fff; --text:#1d2420; --muted:#5d685f; --faint:#8b938c; --grid:#e6e8e2;
  --series:#2a6fdb; --pick:#c2410c; --cur:#6b7280; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#121513; --surface:#1a1e1b; --text:#e5e9e4; --muted:#a3ada5;
  --faint:#7b847d; --grid:#2b322d; --series:#6ea8ff; --pick:#fb923c; --cur:#9ca3af; }} }}
body {{ margin:0; background:var(--bg); color:var(--text); font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:1500px; margin:0 auto; padding:24px 20px 48px; }}
h1 {{ font-size:20px; margin:0 0 4px; }} .sub {{ color:var(--muted); margin:0 0 18px; }}
.tiles {{ display:flex; flex-wrap:wrap; gap:10px; margin-bottom:18px; }}
.tile {{ background:var(--surface); border:1px solid var(--grid); border-radius:10px; padding:10px 14px; min-width:170px; }}
.tile span {{ display:block; font-size:12px; color:var(--muted); }} .tile b {{ font-size:22px; }}
.grid6 {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(420px,1fr)); gap:14px; }}
figure {{ margin:0; background:var(--surface); border:1px solid var(--grid); border-radius:10px; padding:12px 12px 4px; }}
figcaption b {{ display:block; font-size:14px; }} figcaption span {{ font-size:12px; color:var(--muted); }}
svg {{ width:100%; height:auto; display:block; }}
.grid {{ stroke:var(--grid); stroke-width:1; }} .axis {{ stroke:var(--faint); stroke-width:1; }}
.tick, .axlabel {{ fill:var(--muted); font-size:11px; }}
.series {{ fill:none; stroke:var(--series); stroke-width:2; stroke-linejoin:round; stroke-linecap:round; }}
.dot {{ fill:var(--series); stroke:var(--surface); stroke-width:2; }} .hit {{ fill:transparent; }}
.pt:hover .dot {{ r:6; }}
.ref {{ stroke-width:1.5; stroke-dasharray:5 4; }} .ref.cur {{ stroke:var(--cur); }} .ref.pick {{ stroke:var(--pick); stroke-dasharray:none; }}
.ref.thr {{ stroke:var(--faint); }}
.reflabel {{ fill:var(--muted); font-size:11px; paint-order:stroke; stroke:var(--surface); stroke-width:4px; stroke-linejoin:round; }} .reflabel.pick {{ fill:var(--text); font-weight:600; }}
table {{ border-collapse:collapse; width:100%; background:var(--surface); border:1px solid var(--grid); border-radius:10px; margin-top:20px; font-size:12.5px; font-variant-numeric:tabular-nums; }}
th, td {{ padding:6px 10px; border-bottom:1px solid var(--grid); text-align:right; }} th {{ color:var(--muted); font-weight:600; }}
tr.cur td {{ font-weight:700; }}
@media (max-width:520px) {{ .grid6 {{ grid-template-columns:1fr; }} main {{ padding:16px; }} table {{ display:block; overflow-x:auto; }} }}
</style></head><body><main>
<h1>Soil clustering — K sweep</h1>
<p class="sub">{html.escape(os.path.basename(args.sweep_csv))} · {len(rows)} K values ({ks[0]}–{ks[-1]}) ·
{rows[0]['n_points']:,} pixels · hover a point for its value · dashed grey line = K in use today</p>
<div class="tiles">{tiles}</div>
<div class="grid6">{''.join(charts)}</div>
<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>
</main></body></html>"""
    out = args.out or os.path.splitext(args.sweep_csv)[0] + ".html"
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(page)
    print(f"wrote {out}")
    for l, v in picks:
        print(f"  {l:42s} {v}")


if __name__ == "__main__":
    main()
