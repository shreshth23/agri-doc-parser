"""
Soil similarity between districts, from the national soil clusters.

fit_global_full.py labels every 250 m pixel of India with one of K national
clusters and writes, per district, how many pixels fall in each cluster
(<set>_district_labels_full.json). A district's soil is then a K-long share
vector: share[k] = pixels in cluster k / all its pixels. Two districts are
compared by the similarity of those vectors:

  cosine       p.q / (|p| |q|) — clusters are unrelated categories, so a
               district that is all cluster 3 and one that is all cluster 13
               score 0 however alike those two soils are.
  soft         p'Sq / sqrt(p'Sp * q'Sq), S_ij = exp(-d_ij^2 / 2 sigma^2) with
               d_ij the distance between centroids i and j (in the normalised
               feature space they were fitted in) — neighbouring clusters
               earn partial credit. sigma defaults to the median
               nearest-neighbour centroid distance, so a cluster's closest
               neighbour counts ~0.6.

Both lie in [0, 1] (shares and S are non-negative); scores are reported as
percentages. combine() merges a soil score with a climate score.

Districts are keyed by adm2_code — the LGD code of the SOI layer the clusters
were fitted on (tools/era5/config.py districts_fc).

Stdlib only: the scoring web service imports this without numpy.

Usage:
    python -m tools.soilgrids.soil_similarity --district Karnal --method soft --top 10
    python -m tools.soilgrids.soil_similarity --district Jaisalmer --method cosine
"""

from __future__ import annotations

import argparse
import colorsys
import json
import math
import statistics
from functools import lru_cache

from .config import GLOBAL_CLUSTERS_DIR, SOIL_DATA_DIR

# Cluster set (file prefix in soil/global_clusters/) used by each crop
# (CropConfig.crop). The three rice configs share one soil_vector_config, so
# they share one set of clusters.
SOIL_CLUSTER_SETS = {"rice": "rice_short_kharif_soi"}

METHODS = ("cosine", "soft")
LOW_PIXELS = 100   # below this a district's share vector rests on very little soil data

# Shown per cluster in the scoring page / soil map legend, in real units.
LEGEND_FEATURES = [("clay_0_5", "clay %"), ("sand_0_5", "sand %"), ("phh2o_0_5", "pH"),
                   ("soc_0_5", "SOC g/kg"), ("cec_0_5", "CEC")]

ROSTER_PATH = SOIL_DATA_DIR / "all_pixels_soi_manifest.json"   # adm2_code -> district, state


def cluster_set_for(crop: str) -> str | None:
    return SOIL_CLUSTER_SETS.get(crop.lower())


def _paths(cluster_set: str) -> dict:
    return {
        "labels": GLOBAL_CLUSTERS_DIR / f"{cluster_set}_district_labels_full.json",
        "centroids": GLOBAL_CLUSTERS_DIR / f"{cluster_set}_centroids.json",
        "norm_stats": GLOBAL_CLUSTERS_DIR / f"{cluster_set}_norm_stats.json",
    }


def missing_files(cluster_set: str) -> list[str]:
    return [p.name for p in _paths(cluster_set).values() if not p.exists()]


@lru_cache(maxsize=None)
def load_soil_vectors(cluster_set: str) -> tuple[int, dict[int, list[float]], dict[int, int]]:
    """(K, {adm2_code: shares[K]}, {adm2_code: total pixels})."""
    with open(_paths(cluster_set)["labels"], encoding="utf-8") as f:
        data = json.load(f)
    k = int(data["k"])
    vectors, totals = {}, {}
    for d in data["districts"]:
        total = d["total_pixel_count"]
        if not total:
            continue
        shares = [0.0] * k
        for cluster, n in d["cluster_pixel_counts"].items():
            shares[int(cluster)] = n / total
        vectors[int(d["adm2_code"])] = shares
        totals[int(d["adm2_code"])] = total
    return k, vectors, totals


@lru_cache(maxsize=None)
def _centroids(cluster_set: str) -> tuple[list[str], list[list[float]]]:
    with open(_paths(cluster_set)["centroids"], encoding="utf-8") as f:
        data = json.load(f)
    return data["feature_cols"], data["centroids"]


@lru_cache(maxsize=None)
def kernel(cluster_set: str, sigma: float | None = None) -> tuple[float, list[list[float]]]:
    """(sigma used, S) with S_ij = exp(-d_ij^2 / 2 sigma^2) over centroid distances."""
    _, cents = _centroids(cluster_set)
    d = [[math.dist(a, b) for b in cents] for a in cents]
    if sigma is None:
        sigma = statistics.median(min(row[j] for j in range(len(row)) if j != i) for i, row in enumerate(d))
    s = [[math.exp(-(dij ** 2) / (2 * sigma ** 2)) for dij in row] for row in d]
    return sigma, s


def _dot(p, q):
    return sum(a * b for a, b in zip(p, q))


def _quad(p, s, q):
    """p' S q"""
    return sum(pi * _dot(row, q) for pi, row in zip(p, s) if pi)


def similarity(p: list[float], q: list[float], method: str = "cosine", s: list[list[float]] | None = None) -> float:
    """Similarity of two share vectors, 0..1."""
    if method == "cosine":
        den = math.sqrt(_dot(p, p) * _dot(q, q))
        return _dot(p, q) / den if den else 0.0
    if method == "soft":
        den = math.sqrt(_quad(p, s, p) * _quad(q, s, q))
        return _quad(p, s, q) / den if den else 0.0
    raise ValueError(f"Unknown soil similarity method {method!r}; choose from {METHODS}")


def soil_scores(cluster_set: str, source_code: int, method: str = "cosine",
                sigma: float | None = None) -> dict[int, float]:
    """{adm2_code: similarity %} of every district with soil data to the
    source district. Empty when the source has no soil vector."""
    _, vectors, _ = load_soil_vectors(cluster_set)
    p = vectors.get(int(source_code))
    if p is None:
        return {}
    s = kernel(cluster_set, sigma)[1] if method == "soft" else None
    return {code: round(100 * similarity(p, q, method, s), 1) for code, q in vectors.items()}


def soil_flag(cluster_set: str, code: int | None) -> str | None:
    """None when the district's soil vector is usable, else why not."""
    _, vectors, totals = load_soil_vectors(cluster_set)
    if code is None or int(code) not in vectors:
        return "no_soil"
    if totals[int(code)] < LOW_PIXELS:
        return "low_pixels"
    return None


def combine(climate_pct: float, soil_pct: float | None, w_climate: float = 1.0, w_soil: float = 1.0) -> float | None:
    """Weighted geometric mean of (1+C) and (1+S), minus 1:
        exp([w1 ln(1+C) + w2 ln(1+S)] / (w1+w2)) - 1
    with C and S in percent, so the result is also 0-100 and lies between the
    two scores, pulled towards the weaker one (C = 50, S = 38.1 gives 43.7).
    It ranks districts exactly as the log-scale form
    100 [w1 ln(1+C) + w2 ln(1+S)] / [(w1+w2) ln 101] did (a monotonic
    rescaling of it), without that form's lift of middle values (50/50 read
    85 there). With w_soil = 0 it equals climate. Missing soil with
    w_soil > 0 gives None — dropping the term instead would rank a district
    with no soil data above every district whose soil score is below 100."""
    if w_soil > 0 and soil_pct is None:
        return None
    num, den = w_climate * math.log1p(max(climate_pct, 0.0)), w_climate
    if w_soil > 0:
        num += w_soil * math.log1p(max(soil_pct, 0.0))
        den += w_soil
    return round(math.expm1(num / den), 2) if den > 0 else 0.0


# ── Cluster legend (shared with web_service/soilClusterMap) ──────────────────

def _pc1(rows: list[list[float]], iters: int = 500) -> list[float]:
    """First principal direction of `rows` (already centred), by power
    iteration; sign fixed so its largest-magnitude entry is positive."""
    n = len(rows[0])
    cov = [[sum(r[i] * r[j] for r in rows) for j in range(n)] for i in range(n)]
    v = [1.0] * n
    for _ in range(iters):
        w = [_dot(row, v) for row in cov]
        norm = math.sqrt(_dot(w, w)) or 1.0
        v = [x / norm for x in w]
    big = max(range(n), key=lambda i: abs(v[i]))
    return v if v[big] >= 0 else [-x for x in v]


@lru_cache(maxsize=None)
def cluster_legend(cluster_set: str) -> list[dict]:
    """One entry per cluster: id, colour and legend values in real units.
    Clusters are ordered along the first principal component of their
    centroids and given hues in that order, so similar soils get neighbouring
    hues; saturation/value alternate so adjacent hues stay distinguishable."""
    cols, cents = _centroids(cluster_set)
    with open(_paths(cluster_set)["norm_stats"], encoding="utf-8") as f:
        stats = json.load(f)
    k = len(cents)
    mean = [sum(c[j] for c in cents) / k for j in range(len(cols))]
    z = [[c[j] - mean[j] for j in range(len(cols))] for c in cents]
    pc1 = _pc1(z)
    order = sorted(range(k), key=lambda i: _dot(z[i], pc1))
    rank = {cluster: r for r, cluster in enumerate(order)}

    legend = []
    for i in range(k):
        hue = 300.0 * rank[i] / max(k - 1, 1) / 360.0          # 0..300 deg, skips the wrap back to red
        s, v = (0.90, 0.95) if rank[i] % 2 == 0 else (0.60, 0.75)
        r, g, b = colorsys.hsv_to_rgb(hue, s, v)
        real = {c: cents[i][j] * stats[c]["iqr"] + stats[c]["median"] for j, c in enumerate(cols)}
        legend.append({
            "id": i, "hue_deg": round(hue * 360, 1), "s": s, "v": v,
            "color": "%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255)),
            "props": {label: round(real[c], 1) for c, label in LEGEND_FEATURES if c in real},
        })
    return legend


def top_clusters(cluster_set: str, code: int, n: int = 5) -> list[dict]:
    """A district's n largest clusters: id, share %, colour, legend values."""
    _, vectors, _ = load_soil_vectors(cluster_set)
    shares = vectors.get(int(code))
    if shares is None:
        return []
    legend = cluster_legend(cluster_set)
    ranked = sorted(range(len(shares)), key=lambda i: -shares[i])[:n]
    return [{"id": i, "share_pct": round(100 * shares[i], 1), "color": legend[i]["color"],
             "props": legend[i]["props"]} for i in ranked if shares[i] > 0]


# ── CLI ──────────────────────────────────────────────────────────────────────

def _roster() -> dict[int, tuple[str, str]]:
    with open(ROSTER_PATH, encoding="utf-8") as f:
        return {d["adm2_code"]: (d["district"], d["state"]) for d in json.load(f)["districts"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--district", required=True, help="SOI district name (or 'Name, State').")
    parser.add_argument("--method", choices=METHODS, default="cosine")
    parser.add_argument("--set", default=SOIL_CLUSTER_SETS["rice"], help="Cluster set prefix in soil/global_clusters/.")
    parser.add_argument("--sigma", type=float, help="Soft-cosine kernel width (default: median nearest-neighbour distance).")
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args()

    roster = _roster()
    name, _, state = (x.strip() for x in args.district.partition(","))
    hits = [c for c, (d, s) in roster.items() if d.lower() == name.lower() and (not state or s.lower() == state.lower())]
    if len(hits) != 1:
        raise SystemExit(f"{'No' if not hits else 'Several'} SOI district(s) named {args.district!r}"
                         + (f": {[roster[c] for c in hits]} — add ', State'." if hits else "."))
    code = hits[0]
    scores = soil_scores(args.set, code, args.method, args.sigma)
    if not scores:
        raise SystemExit(f"{roster[code][0]} has no soil vector (no SoilGrids pixels).")
    if args.method == "soft":
        print(f"soft cosine, sigma = {kernel(args.set, args.sigma)[0]:.3f}")
    print(f"{roster[code][0]}, {roster[code][1]} — top clusters: "
          + ", ".join(f"c{c['id']} {c['share_pct']}%" for c in top_clusters(args.set, code, 3)))
    ranked = sorted(((s, c) for c, s in scores.items() if c != code), reverse=True)[:args.top]
    for s, c in ranked:
        flag = soil_flag(args.set, c)
        print(f"  {s:6.1f}  {roster[c][0]}, {roster[c][1]}" + (f"  [{flag}]" if flag else ""))


if __name__ == "__main__":
    main()
