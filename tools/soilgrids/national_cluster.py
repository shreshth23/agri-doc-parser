"""
National soil typology — ONE clustering model shared across all of India,
instead of tools/soilgrids/cluster_soil.py's per-district independent
clustering (kept untouched — this is an additive, separate pipeline).

Why: per-district clustering produces cluster IDs that aren't comparable
across districts ("cluster 0" in Nagpur and "cluster 0" in Cuttack are
outputs of two unrelated K-means fits). This pipeline instead fits one
shared clusterer over a stratified national sample, then labels every
district by whichever shared cluster has the most pixels in it — so the
same cluster ID means the same soil regime everywhere it appears.

Three stages, split across machines by what each is good at:

  Stage 0 (GEE, this machine)   Stage 1 (local fit,        Stage 2 (GEE,
  stratified sample:            REMOTE lab server —        this machine)
  ~175 pts/district x 573       training doesn't scale      classify every
  districts ~= 100k points      on GEE, confirmed live —    pixel vs. fixed
  --sample                      see cluster_soil.py's       centroids, vote
                                 50k-point timeout)          per district
                                 --fit (fit_global.py,       --classify
                                 run ON the remote server)

Usage:
    python -m tools.soilgrids.national_cluster --crop tools/era5/crops/rice_short_kharif.json --sample --districts 20   # test subset
    python -m tools.soilgrids.national_cluster --crop tools/era5/crops/rice_short_kharif.json --sample --all            # full ~100k

    # then: scp the sample CSV to the remote server, run fit_global.py there,
    # scp the resulting *_centroids.json back into soil/global_clusters/

    python -m tools.soilgrids.national_cluster --crop tools/era5/crops/rice_short_kharif.json --classify --district "Nagpur"  # test
    python -m tools.soilgrids.national_cluster --crop tools/era5/crops/rice_short_kharif.json --classify --all               # full
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .config import (
    GEE_PROJECT, SOIL_SCALE,
    national_sample_path, national_centroids_path, national_labels_path, national_labels_csv_path,
)
from .soil_vector_config import SoilVectorConfig, load_soil_vector_config
from .cluster_soil import (
    _init_ee, _build_feature_image, get_norm_stats, _normalize_image,
    list_districts, district_geometry,
)


# ── Stage 0: stratified national sample ──────────────────────────────────────

def sample_district(ee, image_norm, feature_cols: list[str], district: dict,
                     points_per_district: int, seed: int) -> list[dict]:
    """Samples points_per_district normalized-feature points from one
    district. Returns plain dicts (feature values + adm2_code), ready to
    write as CSV rows — same points_per_district for every district
    regardless of its size/pixel count (a deliberate stratification choice:
    otherwise a few huge desert districts like Bikaner/Kachchh, 400k+ pixels
    each, would dominate the national sample)."""
    geom = district_geometry(ee, district["ADM2_CODE"])
    fc = image_norm.select(feature_cols).sample(
        region=geom, scale=SOIL_SCALE, numPixels=points_per_district,
        seed=seed, tileScale=4, geometries=False,
    )
    info = fc.getInfo()
    rows = []
    for f in info["features"]:
        row = dict(f["properties"])
        row["adm2_code"] = district["ADM2_CODE"]
        rows.append(row)
    return rows


def run_sample(ee, config: SoilVectorConfig, districts: list[dict]):
    nc = config.national_cluster
    image, feature_cols = _build_feature_image(ee, config)
    stats = get_norm_stats(ee, config, image, feature_cols)
    image_norm = _normalize_image(ee, image, feature_cols, stats)

    out_path = national_sample_path(config.crop_id)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = feature_cols + ["adm2_code"]

    total_rows = 0
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for i, district in enumerate(districts, start=1):
            try:
                rows = sample_district(ee, image_norm, feature_cols, district,
                                        nc.points_per_district, nc.seed)
            except Exception as exc:
                print(f"  [{i}/{len(districts)}] {district['ADM2_NAME']}: [ERROR] {exc}")
                continue
            for row in rows:
                writer.writerow(row)
            total_rows += len(rows)
            print(f"  [{i}/{len(districts)}] {district['ADM2_NAME']}: {len(rows)} points "
                  f"(running total {total_rows})")

    print(f"\nWrote {total_rows} points from {len(districts)} districts -> {out_path}")
    print(f"Next: scp this file to the training server, run fit_global.py there, "
          f"scp {national_centroids_path(config.crop_id).name} back into "
          f"{national_centroids_path(config.crop_id).parent}/")


# ── Stage 2: classify every pixel vs. fixed centroids, vote per district ────

def _load_centroids(config: SoilVectorConfig) -> dict:
    path = national_centroids_path(config.crop_id)
    if not path.exists():
        print(f"[ERROR] No centroids file at {path} — run Stage 1 (fit_global.py, "
              f"on the remote server) first and scp the result here.")
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _build_distance_argmin_image(ee, image_norm, feature_cols: list[str], centroids: list[list[float]]):
    """For each pixel, distance to each of the K fixed centroids (squared
    Euclidean over the normalized feature bands), stacked into a K-band
    image and reduced to the index of the minimum — pure image algebra, no
    iterative training, so (unlike cluster_soil.py's per-district Weka
    training) this stays inside GEE's proven-scalable native raster ops
    regardless of K or district size."""
    normed = image_norm.select(feature_cols)
    # Running minimum over centroids: ee.Image has no arrayArgmin, and this
    # keeps memory at two bands regardless of K.
    best = None
    idx = ee.Image.constant(0)
    for k, centroid in enumerate(centroids):
        centroid_img = ee.Image.constant(centroid).rename(feature_cols)
        dist = normed.subtract(centroid_img).pow(2).reduce(ee.Reducer.sum())
        if best is None:
            best = dist
        else:
            idx = idx.where(dist.lt(best), k)
            best = best.min(dist)
    return idx.rename("national_cluster").toInt()


def classify_district(ee, image_norm, feature_cols: list[str], centroids: list[list[float]],
                       district_geom) -> dict[int, int]:
    """Returns {cluster_id: pixel_count} for every pixel in the district."""
    cluster_img = _build_distance_argmin_image(ee, image_norm, feature_cols, centroids)
    hist = cluster_img.reduceRegion(
        reducer=ee.Reducer.frequencyHistogram(),
        geometry=district_geom, scale=SOIL_SCALE, maxPixels=1e9, bestEffort=True, tileScale=4,
    ).getInfo()
    band_name = list(hist.keys())[0] if hist else "national_cluster"
    return {int(round(float(k))): int(round(float(v))) for k, v in hist.get(band_name, {}).items()}


def build_district_label(ee, image_norm, feature_cols: list[str], centroids: list[list[float]],
                          district: dict) -> dict:
    geom = district_geometry(ee, district["ADM2_CODE"])
    counts = classify_district(ee, image_norm, feature_cols, centroids, geom)
    if not counts:
        raise RuntimeError("No valid pixels found for this district/crop feature set.")
    total = sum(counts.values())
    dominant = max(counts.items(), key=lambda kv: kv[1])
    return {
        "district": district["ADM2_NAME"],
        "state": district["ADM1_NAME"],
        "adm2_code": district["ADM2_CODE"],
        "dominant_cluster": dominant[0],
        "dominant_fraction": round(dominant[1] / total, 4),
        "total_pixel_count": total,
        "cluster_pixel_counts": {str(k): v for k, v in sorted(counts.items())},
    }


def write_label(config: SoilVectorConfig, label: dict):
    path = national_labels_path(config.crop_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    labels = {}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            labels = {(p["district"], p["state"]): p for p in json.load(f)}
    labels[(label["district"], label["state"])] = label
    with open(path, "w", encoding="utf-8") as f:
        json.dump(list(labels.values()), f, indent=2)


def write_labels_csv(config: SoilVectorConfig):
    path = national_labels_path(config.crop_id)
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        labels = json.load(f)
    csv_path = national_labels_csv_path(config.crop_id)
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["district", "state", "adm2_code", "dominant_cluster",
                                                "dominant_fraction", "total_pixel_count"])
        writer.writeheader()
        for label in labels:
            writer.writerow({k: label[k] for k in writer.fieldnames})
    print(f"  [csv] {csv_path} ({len(labels)} rows)")


def run_classify(ee, config: SoilVectorConfig, districts: list[dict]):
    centroids_data = _load_centroids(config)
    centroids = centroids_data["centroids"]
    feature_cols = centroids_data["feature_cols"]
    print(f"Loaded {len(centroids)} national clusters (K={len(centroids)}) for {config.crop_id}")

    image, built_feature_cols = _build_feature_image(ee, config)
    if built_feature_cols != feature_cols:
        print("[ERROR] Current crop config's feature_cols don't match the centroids file's — "
              "re-run Stage 0/1 if soil_vector_config.properties changed since fitting.")
        sys.exit(1)
    stats = get_norm_stats(ee, config, image, feature_cols)
    image_norm = _normalize_image(ee, image, feature_cols, stats)

    ok = 0
    for i, district in enumerate(districts, start=1):
        print(f"[{i}/{len(districts)}] {district['ADM2_NAME']} ({district['ADM1_NAME']}) ...")
        try:
            label = build_district_label(ee, image_norm, feature_cols, centroids, district)
        except Exception as exc:
            print(f"  [ERROR] {district['ADM2_NAME']}: {exc}")
            continue
        write_label(config, label)
        ok += 1
        print(f"  dominant_cluster={label['dominant_cluster']} "
              f"({label['dominant_fraction']*100:.1f}% of {label['total_pixel_count']} px)")

    write_labels_csv(config)
    print(f"\n{ok}/{len(districts)} district labels written -> {national_labels_path(config.crop_id)}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--crop", required=True)
    parser.add_argument("--sample", action="store_true", help="Stage 0: sample points for the national fit.")
    parser.add_argument("--classify", action="store_true", help="Stage 2: classify districts against fixed centroids.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--district", help="One district (ADM2_NAME).")
    group.add_argument("--districts", type=int, help="First N districts from the roster (quick test subset).")
    group.add_argument("--all", action="store_true", help="Every India district.")
    args = parser.parse_args()

    if not args.sample and not args.classify:
        print("[ERROR] Pass --sample and/or --classify.")
        sys.exit(1)

    config = load_soil_vector_config(args.crop)
    if config.national_cluster is None:
        print(f"[ERROR] {args.crop} has no national_cluster_config block.")
        sys.exit(1)

    ee = _init_ee()
    roster = list_districts(ee)

    if args.district:
        matches = [d for d in roster if d["ADM2_NAME"] == args.district]
        if not matches:
            print(f"[ERROR] No district named {args.district!r}.")
            sys.exit(1)
        targets = matches[:1]
    elif args.districts:
        targets = roster[:args.districts]
    else:
        targets = roster

    if args.sample:
        run_sample(ee, config, targets)
    if args.classify:
        run_classify(ee, config, targets)


if __name__ == "__main__":
    main()
