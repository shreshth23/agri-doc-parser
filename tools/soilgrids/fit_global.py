"""
Stage 1 of the national soil typology pipeline — fits ONE shared K-means
model over a stratified national sample (see national_cluster.py --sample).

Runs on the remote training server, NOT the machine that talks to GEE —
deliberately self-contained (no imports from the rest of this repo, no
earthengine-api dependency) so it can be scp'd over and run standalone:

    scp soil/global_clusters/{crop}_sample_points.csv user@server:~/
    scp tools/soilgrids/fit_global.py user@server:~/
    ssh user@server
    pip install scikit-learn pandas   # if not already present
    python fit_global.py --sample {crop}_sample_points.csv --out {crop}_centroids.json \
        --k-min 10 --k-max 40 --k-step 2 --criterion calinski_harabasz --seed 42
    # then scp {crop}_centroids.json back into soil/global_clusters/ on this machine

Why Calinski-Harabasz (or Davies-Bouldin), not silhouette: silhouette is
O(n^2) pairwise distances — at ~100k points that's ~10 billion pairs,
impractically slow on any machine. Calinski-Harabasz/Davies-Bouldin are
O(n), fit for this scale, and give a real data-driven K choice (unlike GEE's
wekaCascadeKMeans, which this replaces).
"""

from __future__ import annotations

import argparse
import json
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sample", required=True, help="Path to the *_sample_points.csv from Stage 0.")
    parser.add_argument("--out", required=True, help="Path to write the *_centroids.json result.")
    parser.add_argument("--k-min", type=int, default=10)
    parser.add_argument("--k-max", type=int, default=40)
    parser.add_argument("--k-step", type=int, default=2)
    parser.add_argument("--criterion", choices=["calinski_harabasz", "davies_bouldin"], default="calinski_harabasz")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--silhouette-sample", type=int, default=5000,
                         help="Cross-check the chosen K with a SAMPLED silhouette score "
                              "(reporting only, not used to pick K) — 0 to skip.")
    args = parser.parse_args()

    try:
        import pandas as pd
        from sklearn.cluster import KMeans
        from sklearn.metrics import calinski_harabasz_score, davies_bouldin_score, silhouette_score
    except ImportError as exc:
        print(f"[ERROR] Missing dependency: {exc}")
        print("Install with: pip install pandas scikit-learn")
        sys.exit(1)

    df = pd.read_csv(args.sample)
    feature_cols = [c for c in df.columns if c != "adm2_code"]
    X = df[feature_cols].values
    print(f"Loaded {len(df)} points x {len(feature_cols)} features from {args.sample}")

    higher_is_better = args.criterion == "calinski_harabasz"
    scorer = calinski_harabasz_score if higher_is_better else davies_bouldin_score

    k_values = list(range(args.k_min, args.k_max + 1, args.k_step))
    scores = []
    print(f"\nSearching K in {k_values} (criterion: {args.criterion})...")
    for k in k_values:
        km = KMeans(n_clusters=k, random_state=args.seed, n_init=10)
        labels = km.fit_predict(X)
        score = scorer(X, labels)
        scores.append({"k": k, "score": score, "inertia": km.inertia_})
        print(f"  K={k:3d}  {args.criterion}={score:.2f}  inertia={km.inertia_:.1f}")

    best = max(scores, key=lambda s: s["score"]) if higher_is_better else min(scores, key=lambda s: s["score"])
    best_k = best["k"]
    print(f"\nBest K = {best_k} ({args.criterion} = {best['score']:.2f})")

    print(f"\nFitting final model at K={best_k} on the full sample...")
    final_km = KMeans(n_clusters=best_k, random_state=args.seed, n_init=10)
    final_labels = final_km.fit_predict(X)

    silhouette_note = None
    if args.silhouette_sample > 0:
        n = min(args.silhouette_sample, len(X))
        sil = silhouette_score(X, final_labels, sample_size=n, random_state=args.seed)
        silhouette_note = {"sample_size": n, "score": sil}
        print(f"Sampled silhouette (reporting only, n={n}): {sil:.3f}")

    out = {
        "crop_id": args.sample.rsplit("_sample_points.csv", 1)[0].rsplit("/", 1)[-1].rsplit("\\", 1)[-1],
        "feature_cols": feature_cols,
        "k": best_k,
        "criterion": args.criterion,
        "k_search": scores,
        "silhouette_check": silhouette_note,
        "n_training_points": len(df),
        "seed": args.seed,
        "centroids": final_km.cluster_centers_.tolist(),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"\nWrote {best_k} centroids -> {args.out}")
    print("Now scp this file back to soil/global_clusters/ on the GEE-side machine.")


if __name__ == "__main__":
    main()
