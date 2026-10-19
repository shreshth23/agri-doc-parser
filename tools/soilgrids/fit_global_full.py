"""
Stage 1 (full-data variant): fit the national soil clustering on EVERY India
pixel (~46M rows) instead of the ~95k stratified sample.

Standalone — no imports from this repo, no earthengine — meant to run on the
lab server. Inputs (copy these over first):
    pixels_rice_short_kharif_01.csv ... _24.csv        (from export_all_pixels.py, Drive folder)
    rice_short_kharif_pixels_manifest.json             (feature_cols + ISRIC divisors)
    rice_short_kharif_norm_stats.json                  (soil/cache/ — median/IQR per feature)

Values in the CSVs are RAW SoilGrids integers. This script converts to real
units (raw / divisor) and applies the SAME median/IQR normalization as the
GEE pipeline, so the resulting centroids drop straight into national_cluster.py
--classify (feature space is identical).

Model: MiniBatchKMeans (plain KMeans on 46M x 20 is impractical). K is a
judgement call here, not an argmax — the soil property space is a continuum
(silhouette ~0.2), so Calinski-Harabasz falls with K and can't pick it. Fit a
list of K values, print CH + sampled silhouette + inertia for each, write one
centroids JSON per K, then choose by interpretability.

Because every row carries adm2_code, this can also produce the per-district
label table (dominant cluster + pixel counts) directly, with no GEE Stage 2.

K sweep (look for saturation before choosing K): --k-range start,stop,step
fits every K, appends one metrics row per K to --sweep-out as soon as it
finishes (safe to kill; --resume skips K already in the CSV), and writes
<out-prefix>_k_sweep_summary.json with the elbow / saturation suggestions.
Plot it with plot_k_sweep.py.

Usage:
    python fit_global_full.py --pixels-dir . --manifest rice_short_kharif_pixels_manifest.json \
        --norm-stats rice_short_kharif_norm_stats.json --k-list 8,12,16,20,24,28,32 \
        --out-prefix rice_short_kharif_full
    # wide sweep, metrics only:
    python fit_global_full.py ... --k-range 2,150,5 --no-centroids \
        --sweep-out rice_short_kharif_k_sweep.csv --resume
    # then, for the chosen K, also write district labels:
    python fit_global_full.py ... --k-list 24 --labels-out rice_short_kharif_district_labels_full.json

The all-attributes export (export_all_attributes.py: soilgrids_all_soi_NN.csv, 64
columns, SOI districts) works with the same crop manifest — the crop's
feature_cols are read out of the wider files. Its norm stats are computed from
the pixels themselves, once (--write-norm-stats), then reused (--norm-stats):
    python fit_global_full.py --pixels-dir soi-data --pattern "soilgrids_all_soi_[0-9][0-9].csv" \
        --manifest rice_short_kharif_pixels_manifest.json         --write-norm-stats rice_short_kharif_soi_norm_stats.json ...
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
import time

SWEEP_FIELDS = ["k", "inertia", "var_explained_pct", "calinski_harabasz", "davies_bouldin",
                "silhouette_sampled", "n_points", "fit_seconds"]


def compute_norm_stats(X, feature_cols):
    """Median and IQR (p75 - p25) of each feature over the loaded pixels, in real
    units. Same {col: {median, iqr}} shape as soil/cache/*_norm_stats.json."""
    import numpy as np
    stats = {}
    for j, col in enumerate(feature_cols):
        p25, p50, p75 = (float(v) for v in np.percentile(X[:, j], [25, 50, 75]))
        iqr = p75 - p25
        stats[col] = {"median": p50, "iqr": iqr if iqr > 1e-9 else 1.0}
    return stats


def load_all(pixels_dir, feature_cols, divisors, stats=None, max_rows=None, seed=42,
             pattern="pixels_*_[0-9][0-9].csv", nodata=-32768):
    """Returns (X normalized, district codes, stats). stats=None computes the
    median/IQR from the loaded pixels themselves."""
    import numpy as np
    import pandas as pd

    files = sorted(f for f in glob.glob(os.path.join(pixels_dir, pattern)) if "_TEST_" not in f)
    if not files:
        print(f"[ERROR] No {pattern} files in {pixels_dir}")
        sys.exit(1)
    print(f"Found {len(files)} chunk files.")

    div = np.array([divisors[c] for c in feature_cols], dtype=np.float32)
    rng = np.random.default_rng(seed)

    xs, codes, dropped = [], [], 0
    for f in files:
        df = pd.read_csv(f, usecols=feature_cols + ["adm2_code"])
        if max_rows:
            keep = rng.random(len(df)) < max_rows
            df = df[keep]
        raw = df[feature_cols].to_numpy(dtype=np.float32)
        code = df["adm2_code"].to_numpy(dtype=np.int32)
        # The all-attributes export keeps a pixel even when some column is missing
        # (written as nodata); a pixel missing any of THIS crop's features is dropped.
        ok = (raw != nodata).all(axis=1)
        dropped += int((~ok).sum())
        xs.append(raw[ok] / div)
        codes.append(code[ok])
        print(f"  {os.path.basename(f)}: {int(ok.sum()):,} rows")
    if dropped:
        print(f"Dropped {dropped:,} pixels with a missing feature value.")
    X = np.concatenate(xs)
    del xs
    if stats is None:
        stats = compute_norm_stats(X, feature_cols)
    X -= np.array([stats[c]["median"] for c in feature_cols], dtype=np.float32)
    X /= np.array([stats[c]["iqr"] for c in feature_cols], dtype=np.float32)
    return X, np.concatenate(codes), stats


def parse_k_range(spec):
    """'2,150,5' -> [2, 5, 10, ..., 150]: start, then every multiple of step up to stop."""
    start, stop, step = (int(v) for v in spec.split(","))
    ks = [start] + [k for k in range(step, stop + 1, step) if k > start]
    return ks


def total_sum_of_squares(X, chunk=2_000_000):
    """Sum of squared distances to the global mean, chunked so no full-size temporary is made."""
    import numpy as np
    mean = X.mean(axis=0, dtype=np.float64)
    tss = 0.0
    for i in range(0, len(X), chunk):
        d = X[i:i + chunk].astype(np.float64) - mean
        tss += float((d * d).sum())
    return tss


def read_sweep(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return [{k: (int(v) if k in ("k", "n_points") else float(v)) for k, v in row.items()}
                for row in csv.DictReader(fh)]


def append_sweep(path, row):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=SWEEP_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def summarize_sweep(rows, sat_threshold):
    """Elbow (kneedle on inertia) + saturation (variance-explained gain per step < threshold pp)."""
    rows = sorted(rows, key=lambda r: r["k"])
    for prev, cur in zip([None] + rows[:-1], rows):
        if prev is None:
            cur["gain_pp_step"] = None
            cur["gain_pp_per_cluster"] = None
        else:
            gain = cur["var_explained_pct"] - prev["var_explained_pct"]
            cur["gain_pp_step"] = round(gain, 4)
            cur["gain_pp_per_cluster"] = round(gain / (cur["k"] - prev["k"]), 4)
    out = {"n_k": len(rows), "sat_threshold_pp_per_step": sat_threshold, "table": rows}
    if len(rows) < 3:
        return out

    ks = [r["k"] for r in rows]
    inert = [r["inertia"] for r in rows]
    # Kneedle: normalise both axes to [0, 1]; the knee is the point farthest below the chord
    # joining the first and last points of the (decreasing, convex) inertia curve.
    x = [(k - ks[0]) / (ks[-1] - ks[0]) for k in ks]
    y = [(v - min(inert)) / ((max(inert) - min(inert)) or 1.0) for v in inert]
    dist = [(1 - xi) - yi for xi, yi in zip(x, y)]
    out["elbow_k"] = ks[max(range(len(ks)), key=lambda i: dist[i])]

    # Saturation: smallest K after which every further step gains < threshold pp of variance explained.
    sat = None
    for i in range(len(rows)):
        later = [r["gain_pp_step"] for r in rows[i + 1:]]
        if later and all(g < sat_threshold for g in later):
            sat = rows[i]["k"]
            break
    out["saturation_k"] = sat
    out["best_davies_bouldin_k"] = min(rows, key=lambda r: r["davies_bouldin"])["k"]
    out["best_silhouette_k"] = max(rows, key=lambda r: r["silhouette_sampled"])["k"]
    out["best_calinski_harabasz_k"] = max(rows, key=lambda r: r["calinski_harabasz"])["k"]
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pixels-dir", required=True)
    p.add_argument("--manifest", required=True)
    ng = p.add_mutually_exclusive_group(required=True)
    ng.add_argument("--norm-stats", help="Existing median/IQR JSON to normalize with.")
    ng.add_argument("--write-norm-stats", metavar="PATH",
                    help="Compute median/IQR from the loaded pixels, write them to PATH and normalize with "
                         "them. Do this once on the full data, then pass PATH as --norm-stats afterwards.")
    p.add_argument("--pattern", default="pixels_*_[0-9][0-9].csv",
                   help="Chunk file pattern inside --pixels-dir. For the all-attributes export: "
                        "'soilgrids_all_soi_[0-9][0-9].csv'")
    kg =p.add_mutually_exclusive_group(required=True)
    kg.add_argument("--k-list", help="Comma-separated K values, e.g. 8,12,16,20,24")
    kg.add_argument("--k-range", help="start,stop,step -> start, then every multiple of step up to stop "
                                      "(e.g. 2,150,5 -> 2,5,10,...,150)")
    p.add_argument("--sweep-out", help="CSV that gets one metrics row per K as soon as that K finishes.")
    p.add_argument("--resume", action="store_true", help="Skip K values already present in --sweep-out.")
    p.add_argument("--no-centroids", action="store_true", help="Don't write a centroids JSON per K (sweeps).")
    p.add_argument("--sat-threshold", type=float, default=1.0,
                   help="Saturation = gain in %% variance explained per sweep step below this (default 1.0).")
    p.add_argument("--out-prefix", default="rice_short_kharif_full")
    p.add_argument("--labels-out", help="Write per-district dominant-cluster table for the LAST K in --k-list.")
    p.add_argument("--fit-fraction", type=float, default=None,
                   help="Randomly keep this fraction of rows (0-1) — quick dry run / low-RAM servers.")
    p.add_argument("--score-sample", type=int, default=1_000_000, help="Rows used for Calinski-Harabasz.")
    p.add_argument("--silhouette-sample", type=int, default=20_000)
    p.add_argument("--batch-size", type=int, default=100_000)
    p.add_argument("--n-init", type=int, default=3)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    ks = [int(k) for k in args.k_list.split(",")] if args.k_list else parse_k_range(args.k_range)
    if args.resume and args.sweep_out:
        done = {r["k"] for r in read_sweep(args.sweep_out)}
        skipped = [k for k in ks if k in done]
        ks = [k for k in ks if k not in done]
        if skipped:
            print(f"--resume: skipping K already in {args.sweep_out}: {skipped}")
    if not ks:
        print("Nothing to fit: every requested K is already in the sweep CSV.")
        if args.sweep_out:
            json.dump(summarize_sweep(read_sweep(args.sweep_out), args.sat_threshold),
                      open(f"{args.out_prefix}_k_sweep_summary.json", "w", encoding="utf-8"), indent=2)
        return
    print(f"K values to fit ({len(ks)}): {ks}")

    try:
        import numpy as np
        from sklearn.cluster import MiniBatchKMeans
        from sklearn.metrics import calinski_harabasz_score, davies_bouldin_score, silhouette_score
    except ImportError as exc:
        print(f"[ERROR] {exc}\nInstall: pip install --user numpy pandas scikit-learn")
        sys.exit(1)

    manifest = json.load(open(args.manifest, encoding="utf-8"))
    stats = json.load(open(args.norm_stats, encoding="utf-8")) if args.norm_stats else None
    feature_cols = manifest["feature_cols"]

    t0 = time.time()
    X, codes, stats = load_all(args.pixels_dir, feature_cols, manifest["isric_divisors"], stats,
                               max_rows=args.fit_fraction, seed=args.seed, pattern=args.pattern)
    if args.write_norm_stats:
        json.dump(stats, open(args.write_norm_stats, "w", encoding="utf-8"), indent=2)
        print(f"Normalization stats computed from {X.shape[0]:,} pixels -> {args.write_norm_stats}"
              + ("  [from a --fit-fraction sample, not the full data]" if args.fit_fraction else ""))
    print(f"\nLoaded {X.shape[0]:,} pixels x {X.shape[1]} features "
          f"({X.nbytes/1e9:.1f} GB float32) in {time.time()-t0:.0f}s\n")

    rng = np.random.default_rng(args.seed)
    score_idx = rng.choice(len(X), size=min(args.score_sample, len(X)), replace=False)
    sil_idx = rng.choice(len(X), size=min(args.silhouette_sample, len(X)), replace=False)

    tss = total_sum_of_squares(X)
    summary = []
    for k in ks:
        t = time.time()
        km = MiniBatchKMeans(n_clusters=k, batch_size=args.batch_size, n_init=args.n_init,
                             random_state=args.seed, max_iter=200, reassignment_ratio=0.01)
        km.fit(X)
        fit_s = time.time() - t
        score_labels = km.predict(X[score_idx])
        ch = calinski_harabasz_score(X[score_idx], score_labels)
        db = davies_bouldin_score(X[score_idx], score_labels)
        sil = silhouette_score(X[sil_idx], km.predict(X[sil_idx]))
        ve = 100.0 * (1.0 - float(km.inertia_) / tss)
        summary.append({"k": k, "calinski_harabasz": float(ch), "silhouette_sampled": float(sil),
                        "inertia": float(km.inertia_)})
        print(f"K={k:3d}  var_explained={ve:6.2f}%  CH={ch:10.1f}  DB={db:.3f}  "
              f"silhouette(n={len(sil_idx):,})={sil:.3f}  inertia={km.inertia_:.4g}  ({time.time()-t:.0f}s)",
              flush=True)

        if args.sweep_out:
            append_sweep(args.sweep_out, {
                "k": k, "inertia": float(km.inertia_), "var_explained_pct": round(ve, 4),
                "calinski_harabasz": round(float(ch), 3), "davies_bouldin": round(float(db), 5),
                "silhouette_sampled": round(float(sil), 5), "n_points": int(len(X)),
                "fit_seconds": round(fit_s, 1)})

        if args.no_centroids and not (args.labels_out and k == ks[-1]):
            continue

        out = {
            "crop_id": manifest["crop_id"], "feature_cols": feature_cols, "k": k,
            "criterion": "chosen_by_user", "fit": "MiniBatchKMeans on all pixels",
            "n_training_points": int(len(X)), "seed": args.seed,
            "norm_stats": os.path.basename(args.norm_stats or args.write_norm_stats),
            "k_search": summary, "silhouette_check": {"sample_size": int(len(sil_idx)), "score": float(sil)},
            "centroids": km.cluster_centers_.tolist(),
        }
        path = f"{args.out_prefix}_K{k}_centroids.json"
        json.dump(out, open(path, "w", encoding="utf-8"), indent=2)
        print(f"   -> {path}")

        if args.labels_out and k == ks[-1]:
            labels = km.predict(X)
            table = {}
            for code, lab in zip(codes.tolist(), labels.tolist()):
                d = table.setdefault(code, {})
                d[lab] = d.get(lab, 0) + 1
            rows = []
            for code, counts in sorted(table.items()):
                total = sum(counts.values())
                dom = max(counts.items(), key=lambda kv: kv[1])
                rows.append({"adm2_code": code, "dominant_cluster": dom[0],
                             "dominant_fraction": round(dom[1] / total, 4), "total_pixel_count": total,
                             "cluster_pixel_counts": {str(a): b for a, b in sorted(counts.items())}})
            json.dump({"k": k, "districts": rows}, open(args.labels_out, "w", encoding="utf-8"), indent=2)
            print(f"   -> {args.labels_out} ({len(rows)} districts)")

    if args.sweep_out:
        res = summarize_sweep(read_sweep(args.sweep_out), args.sat_threshold)
        path = f"{args.out_prefix}_k_sweep_summary.json"
        json.dump(res, open(path, "w", encoding="utf-8"), indent=2)
        print(f"\nSweep over {res['n_k']} K values -> {path}")
        for key in ("elbow_k", "saturation_k", "best_calinski_harabasz_k", "best_davies_bouldin_k",
                    "best_silhouette_k"):
            if key in res:
                print(f"  {key:26s} {res[key]}")
        print(f"Plot: python plot_k_sweep.py {args.sweep_out}")

    if not args.no_centroids:
        print("\nDone. One centroids JSON per K written; scp the one you pick back into soil/global_clusters/ as "
              "rice_short_kharif_centroids.json.")


if __name__ == "__main__":
    main()
