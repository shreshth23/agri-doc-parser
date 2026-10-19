"""
District soil cluster vectors — GEE-native pixel clustering per crop.

For a given crop's soil_vector_config (see soil_vector_config.py), and for
one district (FAO/GAUL/2015/level2), this:
  1. Builds a multi-band ee.Image of the crop's selected SoilGrids
     properties/depths, unit-converted to real values.
  2. Normalizes each band using a robust (median/IQR) scale fitted once per
     crop over an India-wide bounding box, cached locally so every district
     under that crop is comparable.
  3. Trains an ee.Clusterer (Weka cascade K-means, auto-selects K in
     [k_min, k_max]) on a bounded random pixel sample within the district,
     then applies it to EVERY pixel in the district server-side
     (image.cluster()) — not just the training sample.
  4. Reads back, in two reduceRegion calls, the exact pixel count per cluster
     (frequencyHistogram) and the exact per-cluster mean of every band, both
     raw and normalized (mean().group()) — both computed over the full
     district raster, not a sample.
  5. Selects the smallest set of clusters (sorted by area, largest first)
     whose cumulative pixel share reaches representation.dominant_coverage
     (bounded by min_clusters/max_clusters), and writes the district's soil
     profile.

No local raster/ML dependencies (no rasterio, no scikit-learn) — clustering
runs entirely on GEE; only earthengine-api is used, matching the rest of
this repo's geospatial stack.

Terminology note: these are analytical "soil clusters" / "dominant soil
regimes", not formal pedological soil-type classifications — the clustering
reflects the selected SoilGrids properties, nothing more.

Usage:
    python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --district "Cuttack"
    python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --all
    python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --all --recompute-norm-stats
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .config import (
    GEE_PROJECT, DISTRICTS_FC, INDIA_FILTER, SOIL_SCALE, SOIL_PROPERTIES,
    VECTORS_DIR, norm_stats_path, profiles_path, vectors_csv_path,
    soil_cluster_asset_id, task_state_path,
)
from .soil_vector_config import SoilVectorConfig, load_soil_vector_config, feature_col_name

DEFAULT_MAX_TRAINING_PIXELS = 5000

# ee.Image.pixelLonLat() band names — carried alongside the soil-property
# bands through the same grouped-mean reduceRegion call so each cluster's
# geographic center comes back "for free" in the same request, rather than a
# separate reduceRegion. Kept out of feature_cols entirely so they never leak
# into centroid_raw/centroid_normalized (which stay purely soil-property
# values, driven only by feature_cols).
SPATIAL_BAND_NAMES = ["centroid_lon", "centroid_lat"]


def _init_ee():
    import ee
    try:
        ee.Initialize(project=GEE_PROJECT)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=GEE_PROJECT)
    return ee


# ── Feature image ────────────────────────────────────────────────────────────

def _build_feature_image(ee, config: SoilVectorConfig):
    """Returns (ee.Image with one band per (property, depth), feature_cols list)."""
    bands = []
    feature_cols = []
    for prop, spec in config.properties.items():
        factor = SOIL_PROPERTIES[prop]
        src = ee.Image(f"projects/soilgrids-isric/{prop}_mean")
        for depth in spec.depths:
            band_name = f"{prop}_{depth}_mean"
            col = feature_col_name(prop, depth)
            bands.append(src.select(band_name).divide(factor).rename(col))
            feature_cols.append(col)
    image = bands[0]
    for b in bands[1:]:
        image = image.addBands(b)
    return image, feature_cols


# ── Global robust normalization stats (per crop, cached) ────────────────────

def _india_bbox(ee):
    """Bounding box (not exact dissolve) of India's districts — cheap enough
    for reduceRegion to use as a normalization-stats footprint. Slight
    over-coverage into border regions of neighboring countries is acceptable
    here since it only affects the robust median/IQR reference, not the
    per-district cluster values themselves."""
    districts = ee.FeatureCollection(DISTRICTS_FC).filter(ee.Filter.eq(*INDIA_FILTER))
    return districts.geometry().bounds()


def _compute_norm_stats(ee, image, feature_cols: list[str]) -> dict[str, dict[str, float]]:
    """Robust per-band scale: median + IQR (p75-p25), computed once over an
    India-wide bounding box. bestEffort lets GEE auto-coarsen the scale to
    fit the pixel budget rather than failing outright on such a large area."""
    stats_raw = image.reduceRegion(
        reducer=ee.Reducer.percentile([25, 50, 75]),
        geometry=_india_bbox(ee),
        scale=SOIL_SCALE,
        maxPixels=1e13,
        bestEffort=True,
        tileScale=8,
    ).getInfo()

    stats: dict[str, dict[str, float]] = {}
    for col in feature_cols:
        p25 = stats_raw.get(f"{col}_p25")
        p50 = stats_raw.get(f"{col}_p50")
        p75 = stats_raw.get(f"{col}_p75")
        if p25 is None or p50 is None or p75 is None:
            raise RuntimeError(f"Normalization stats missing for feature {col!r}: {stats_raw}")
        iqr = p75 - p25
        stats[col] = {"median": p50, "iqr": iqr if iqr > 1e-9 else 1.0}
    return stats


def get_norm_stats(ee, config: SoilVectorConfig, image, feature_cols: list[str], force: bool = False) -> dict:
    path = norm_stats_path(config.crop_id)
    if path.exists() and not force:
        with open(path, encoding="utf-8") as f:
            cached = json.load(f)
        if sorted(cached.keys()) == sorted(feature_cols):
            return cached
        print(f"  [norm-stats] cached stats at {path} don't match current feature set — recomputing.")

    print(f"  [norm-stats] computing robust (median/IQR) normalization stats for {config.crop_id} "
          f"over {len(feature_cols)} features (India bbox, this can take a minute)...")
    stats = _compute_norm_stats(ee, image, feature_cols)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(f"  [norm-stats] cached -> {path}")
    return stats


def _normalize_image(ee, image, feature_cols: list[str], stats: dict):
    median_img = ee.Image.constant([stats[c]["median"] for c in feature_cols]).rename(feature_cols)
    iqr_img    = ee.Image.constant([stats[c]["iqr"]    for c in feature_cols]).rename(feature_cols)
    return image.select(feature_cols).subtract(median_img).divide(iqr_img)


# ── District geometry lookup ─────────────────────────────────────────────────

def list_districts(ee) -> list[dict]:
    """Lightweight roster (no geometry) — {ADM1_NAME, ADM2_NAME, ADM2_CODE}."""
    fc = (
        ee.FeatureCollection(DISTRICTS_FC)
        .filter(ee.Filter.eq(*INDIA_FILTER))
        .select(["ADM1_NAME", "ADM2_NAME", "ADM2_CODE"], None, False)  # retainGeometry=False
    )
    return [f["properties"] for f in fc.getInfo()["features"]]


def district_geometry(ee, adm2_code):
    fc = ee.FeatureCollection(DISTRICTS_FC).filter(ee.Filter.eq("ADM2_CODE", adm2_code))
    return fc.geometry()


# ── Clustering for one district ──────────────────────────────────────────────

def cluster_district(
    ee,
    image, image_norm, feature_cols: list[str],
    district_geom,
    config: SoilVectorConfig,
    max_training_pixels: int = DEFAULT_MAX_TRAINING_PIXELS,
) -> dict:
    """Returns {cluster_id: {"pixel_count": int, "centroid_raw": {...}, "centroid_normalized": {...}}}."""
    cs = config.clustering

    training = image_norm.sample(
        region=district_geom, scale=SOIL_SCALE, numPixels=max_training_pixels,
        seed=cs.seed, tileScale=4,
    )

    clusterer = getattr(ee.Clusterer, cs.algorithm)(minClusters=cs.k_min, maxClusters=cs.k_max)
    clusterer = clusterer.train(features=training, inputProperties=feature_cols)

    clustered = image_norm.cluster(clusterer).rename("cluster")

    norm_renamed = image_norm.rename([f"norm_{c}" for c in feature_cols])
    lonlat = ee.Image.pixelLonLat().rename(SPATIAL_BAND_NAMES)
    combined = image.select(feature_cols).addBands(norm_renamed).addBands(lonlat).addBands(clustered)

    hist = clustered.reduceRegion(
        reducer=ee.Reducer.frequencyHistogram(),
        geometry=district_geom, scale=SOIL_SCALE, maxPixels=1e9, bestEffort=True, tileScale=4,
    ).getInfo()
    counts = {int(float(k)): int(v) for k, v in hist.get("cluster", {}).items()}
    if not counts:
        raise RuntimeError("No valid pixels found for this district/crop feature set.")

    # value_band_names is the exact order fed into the repeated mean() reducer
    # (raw feature_cols, then norm_-prefixed feature_cols, then the geographic
    # centroid bands) — reduceRegion with a .group()-wrapped reducer returns
    # "mean" as a positional array, not a dict keyed by band name, so it must
    # be zipped back manually.
    value_band_names = feature_cols + [f"norm_{c}" for c in feature_cols] + SPATIAL_BAND_NAMES
    n_value_bands = len(value_band_names)
    grouped = combined.reduceRegion(
        reducer=ee.Reducer.mean().repeat(n_value_bands).group(groupField=n_value_bands, groupName="cluster"),
        geometry=district_geom, scale=SOIL_SCALE, maxPixels=1e9, bestEffort=True, tileScale=4,
    ).getInfo()

    clusters = {}
    for g in grouped["groups"]:
        cid = int(round(g["cluster"]))
        values = dict(zip(value_band_names, g["mean"]))
        centroid_raw = {c: values[c] for c in feature_cols}
        centroid_norm = {c: values[f"norm_{c}"] for c in feature_cols}
        clusters[cid] = {
            "pixel_count": counts.get(cid, 0),
            "centroid_raw": centroid_raw,
            "centroid_normalized": centroid_norm,
            "centroid_point": {"lon": values["centroid_lon"], "lat": values["centroid_lat"]},
        }
    return clusters


# ── Dominant-cluster selection ───────────────────────────────────────────────

def select_dominant_clusters(clusters: dict, config: SoilVectorConfig) -> dict:
    rep = config.representation
    total = sum(c["pixel_count"] for c in clusters.values())
    ranked = sorted(clusters.items(), key=lambda kv: kv[1]["pixel_count"], reverse=True)

    selected = []
    cumulative = 0.0
    for cid, c in ranked:
        if len(selected) >= rep.max_clusters:
            break
        area_fraction = c["pixel_count"] / total
        selected.append((cid, c, area_fraction))
        cumulative += area_fraction
        if len(selected) >= rep.min_clusters and cumulative >= rep.dominant_coverage:
            break

    return {
        "coverage_target": rep.dominant_coverage,
        "coverage_actual": round(cumulative, 4),
        "total_pixel_count": total,
        "clusters": [
            {
                "cluster_id": cid,
                "area_fraction": round(frac, 4),
                "pixel_count": c["pixel_count"],
                "centroid_raw": {k: round(v, 4) for k, v in c["centroid_raw"].items()},
                "centroid_normalized": {k: round(v, 4) for k, v in c["centroid_normalized"].items()},
                "centroid_point": {k: round(v, 5) for k, v in c["centroid_point"].items()},
            }
            for cid, c, frac in selected
        ],
    }


# ── One district end-to-end ──────────────────────────────────────────────────

def build_district_profile(
    ee, config: SoilVectorConfig, image, image_norm, feature_cols: list[str],
    district: dict, max_training_pixels: int = DEFAULT_MAX_TRAINING_PIXELS,
) -> dict:
    geom = district_geometry(ee, district["ADM2_CODE"])
    clusters = cluster_district(ee, image, image_norm, feature_cols, geom, config, max_training_pixels)
    profile = select_dominant_clusters(clusters, config)
    profile.update({
        "district": district["ADM2_NAME"],
        "state": district["ADM1_NAME"],
        "adm2_code": district["ADM2_CODE"],
        "crop": config.crop_id,
    })
    return profile


# ── Output writers ────────────────────────────────────────────────────────────

def _profile_key(p: dict) -> tuple:
    # district NAME alone isn't unique across India (e.g. "Bilaspur" exists
    # in both Chhattisgarh and Himachal Pradesh) — keying the merge by name
    # only silently clobbered same-named districts from different states.
    return (p["district"], p["state"])


def write_profile(config: SoilVectorConfig, profile: dict):
    path = profiles_path(config.crop_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    profiles = {}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            profiles = {_profile_key(p): p for p in json.load(f)}
    profiles[_profile_key(profile)] = profile
    with open(path, "w", encoding="utf-8") as f:
        json.dump(list(profiles.values()), f, indent=2)


def write_vectors_csv(config: SoilVectorConfig, feature_cols: list[str]):
    """Regenerates the flattened CSV (one row per district x cluster) from
    the full profiles JSON — call after all districts of interest are done."""
    profiles_file = profiles_path(config.crop_id)
    if not profiles_file.exists():
        return
    with open(profiles_file, encoding="utf-8") as f:
        profiles = json.load(f)

    csv_path = vectors_csv_path(config.crop_id)
    fieldnames = (
        ["district", "state", "cluster_id", "area_fraction", "pixel_count", "centroid_lon", "centroid_lat"]
        + feature_cols
        + [f"norm_{c}" for c in feature_cols]
    )
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for p in profiles:
            for c in p["clusters"]:
                point = c.get("centroid_point", {})
                row = {
                    "district": p["district"], "state": p["state"],
                    "cluster_id": c["cluster_id"], "area_fraction": c["area_fraction"],
                    "pixel_count": c["pixel_count"],
                    "centroid_lon": point.get("lon"), "centroid_lat": point.get("lat"),
                }
                row.update(c["centroid_raw"])
                row.update({f"norm_{k}": v for k, v in c["centroid_normalized"].items()})
                writer.writerow(row)
    print(f"  [csv] {csv_path} ({sum(len(p['clusters']) for p in profiles)} rows)")


# ── Async batch export: server-side .map() over districts ──────────────────
# Same computation as cluster_district()/build_district_profile() above, but
# expressed as one lazy graph submitted via ee.batch.Export.table.toAsset
# instead of looped Python calls — GEE computes every district on Google's
# servers as a background task; nothing needs to stay running locally while
# it works. Mirrors the existing tools/era5/export_daily.py pattern.

def _district_cluster_fn(ee, image, image_norm, feature_cols: list[str], config: SoilVectorConfig,
                          max_training_pixels: int = DEFAULT_MAX_TRAINING_PIXELS):
    """Returns a pure server-side function(feature) -> feature (no getInfo
    calls) suitable for districts_fc.map(). Attaches the two reduceRegion
    results (pixel histogram, grouped centroid means) as feature properties
    for GEE to serialize into the exported table asset."""
    cs = config.clustering
    norm_names = [f"norm_{c}" for c in feature_cols]
    value_band_names = feature_cols + norm_names + SPATIAL_BAND_NAMES
    n_value_bands = len(value_band_names)

    def fn(feature):
        geom = feature.geometry()
        training = image_norm.sample(
            region=geom, scale=SOIL_SCALE, numPixels=max_training_pixels,
            seed=cs.seed, tileScale=4,
        )

        def do_cluster():
            clusterer = getattr(ee.Clusterer, cs.algorithm)(minClusters=cs.k_min, maxClusters=cs.k_max)
            clusterer = clusterer.train(features=training, inputProperties=feature_cols)
            clustered = image_norm.cluster(clusterer).rename("cluster")

            norm_renamed = image_norm.rename(norm_names)
            lonlat = ee.Image.pixelLonLat().rename(SPATIAL_BAND_NAMES)
            combined = image.select(feature_cols).addBands(norm_renamed).addBands(lonlat).addBands(clustered)

            hist = clustered.reduceRegion(
                reducer=ee.Reducer.frequencyHistogram(),
                geometry=geom, scale=SOIL_SCALE, maxPixels=1e9, bestEffort=True, tileScale=4,
            )
            grouped = combined.reduceRegion(
                reducer=ee.Reducer.mean().repeat(n_value_bands).group(groupField=n_value_bands, groupName="cluster"),
                geometry=geom, scale=SOIL_SCALE, maxPixels=1e9, bestEffort=True, tileScale=4,
            )

            # Export.table.toAsset rejects ANY array/dict-valued feature
            # property (confirmed live: both List<Dictionary> and plain
            # List<Float> were rejected with "invalid type") — a table
            # asset's schema is scalar columns only. So every structured
            # result gets string-encoded server-side and parsed back into
            # Python structures on download. "%d" also fails outright
            # (Number.format requires a strictly Long-typed value;
            # reduceRegion counts on very small/irregular district
            # boundaries come back as fractional area-weighted pixel
            # counts, e.g. 251.66, not clean integers) — use a float-safe
            # pattern everywhere and round on parse instead.
            hist_dict = ee.Dictionary(hist.get("cluster"))
            hist_str = hist_dict.keys().map(
                lambda k: ee.String(k).cat(":").cat(hist_dict.getNumber(k).format("%.4f"))
            ).join(",")

            groups = ee.List(grouped.get("groups"))
            ids_str = groups.map(
                lambda g: ee.Number(ee.Dictionary(g).get("cluster")).format("%.4f")
            ).join(",")
            means_str = groups.map(
                lambda g: ee.List(ee.Dictionary(g).get("mean"))
                    .map(lambda v: ee.Number(v).format("%.6f"))
                    .join(",")
            ).join(";")

            return feature.set({
                "cluster_hist_str": hist_str,      # "0:32848,1:26041"
                "cluster_ids_str": ids_str,         # "0,1"
                "cluster_means_str": means_str,     # "<n_value_bands csv>;<n_value_bands csv>;..."
                "soil_error": "",
            })

        def no_data():
            # A district can have too few (or zero) valid training pixels
            # under this crop's feature set — a fully masked/no-data
            # island or an oddly-shaped boundary sliver. clusterer.train()
            # throws outright on empty input and kills the WHOLE batch
            # task if not guarded (confirmed live: "No data was found in
            # training input" failed all 573 districts at once) — so the
            # branch is chosen server-side, per feature, before train() is
            # ever called on this district.
            return feature.set({
                "cluster_hist_str": "", "cluster_ids_str": "", "cluster_means_str": "",
                "soil_error": "insufficient training pixels",
            })

        return ee.Feature(ee.Algorithms.If(training.size().gte(cs.k_min), do_cluster(), no_data()))

    return fn


def submit_batch_export(
    ee, config: SoilVectorConfig, image, image_norm, feature_cols: list[str],
    district_names: list[str] | None = None,
    max_training_pixels: int = DEFAULT_MAX_TRAINING_PIXELS,
) -> str:
    """Submits ONE async task clustering every requested district server-side.
    district_names=None means every India district (the real full run);
    a name list is treated as a smaller *_test asset/task, kept separate so
    it can't collide with (or get overwritten by) the eventual full run."""
    fc = ee.FeatureCollection(DISTRICTS_FC).filter(ee.Filter.eq(*INDIA_FILTER))
    suffix = ""
    if district_names:
        fc = fc.filter(ee.Filter.inList("ADM2_NAME", district_names))
        suffix = "test"
    fc = fc.select(["ADM1_NAME", "ADM2_NAME", "ADM2_CODE"])  # keeps geometry (no retainGeometry=False here)

    fn = _district_cluster_fn(ee, image, image_norm, feature_cols, config, max_training_pixels)
    results_fc = fc.map(fn)

    asset_id = soil_cluster_asset_id(config.crop_id, suffix)
    description = f"soil_clusters_{config.crop_id}" + (f"_{suffix}" if suffix else "")

    # Export.table.toAsset refuses to overwrite an existing asset outright
    # ("Cannot overwrite asset ...") — a rerun (e.g. after a schema change
    # like adding centroid_point) always hits this on the second submit, so
    # clear the stale asset from a prior run first rather than surfacing a
    # confusing failure after the task has already been queued.
    try:
        ee.data.deleteAsset(asset_id)
    except Exception:
        pass  # didn't exist yet — nothing to clear

    task = ee.batch.Export.table.toAsset(collection=results_fc, description=description, assetId=asset_id)
    task.start()

    state_path = task_state_path(config.crop_id, suffix)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump({
            "description": description, "asset_id": asset_id,
            "feature_cols": feature_cols, "district_names": district_names,
        }, f, indent=2)

    print(f"Submitted GEE batch task: {description}")
    print(f"  destination asset: {asset_id}")
    print(f"  task state saved -> {state_path}")
    print("This now runs on Google's servers — your laptop doesn't need to stay on.")
    print(f"Check back later with: --check --crop {config.crop_id} " +
          ("--all" if not district_names else f"--districts \"{','.join(district_names)}\""))
    return description


def _parse_hist_str(s: str) -> dict[int, int]:
    """'0:32848.0000,1:26041.0000' -> {0: 32848, 1: 26041}. Counts near a
    district boundary can come back area-weighted/fractional — rounded here."""
    if not s:
        return {}
    out = {}
    for pair in s.split(","):
        k, v = pair.split(":")
        out[int(round(float(k)))] = int(round(float(v)))
    return out


def _parse_ids_str(s: str) -> list[int]:
    """'0.0000,1.0000' -> [0, 1]"""
    return [int(round(float(x))) for x in s.split(",")] if s else []


def _parse_means_str(s: str) -> list[list[float]]:
    """'<csv>;<csv>;...' -> [[floats], [floats], ...], one list per cluster."""
    if not s:
        return []
    return [[float(v) for v in group.split(",")] for group in s.split(";")]


def check_batch_export(ee, config: SoilVectorConfig, is_test: bool = False):
    """Checks the submitted task's status; if COMPLETED, downloads the result
    asset and writes district profiles exactly as the synchronous path does."""
    suffix = "test" if is_test else ""
    state_path = task_state_path(config.crop_id, suffix)
    if not state_path.exists():
        print(f"No submitted task found for {config.crop_id!r}" + (" (test batch)" if is_test else "") +
              " — run with --submit first.")
        return

    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)

    tasks = [t for t in ee.batch.Task.list() if t.config.get("description") == state["description"]]
    if not tasks:
        print(f"No matching GEE task found for description {state['description']!r} "
              f"(it may have aged out of the task list).")
        return
    task = tasks[0]
    print(f"Task {state['description']}: {task.state}")
    if task.state in ("READY", "RUNNING", "UNSUBMITTED"):
        print("Still running on GEE's servers — check back later.")
        return
    if task.state != "COMPLETED":
        print(f"Task did not complete successfully: {task.status()}")
        return

    feature_cols = state["feature_cols"]
    value_band_names = feature_cols + [f"norm_{c}" for c in feature_cols] + SPATIAL_BAND_NAMES

    fc = ee.FeatureCollection(state["asset_id"])
    features = fc.getInfo()["features"]
    print(f"Downloaded {len(features)} district results from {state['asset_id']}.")

    ok_count = 0
    skipped = []
    for f in features:
        props = f["properties"]
        hist = _parse_hist_str(props.get("cluster_hist_str", ""))
        cluster_ids = _parse_ids_str(props.get("cluster_ids_str", ""))
        means_by_cluster = _parse_means_str(props.get("cluster_means_str", ""))
        clusters = {}
        for cid, vals in zip(cluster_ids, means_by_cluster):
            values = dict(zip(value_band_names, vals))
            clusters[cid] = {
                "pixel_count": hist.get(cid, 0),
                "centroid_raw": {c: values[c] for c in feature_cols},
                "centroid_normalized": {c: values[f"norm_{c}"] for c in feature_cols},
                "centroid_point": {"lon": values["centroid_lon"], "lat": values["centroid_lat"]},
            }
        if not clusters:
            reason = props.get("soil_error") or "no clusters returned"
            print(f"  [WARN] {props['ADM2_NAME']}: {reason} — skipped.")
            skipped.append(props["ADM2_NAME"])
            continue
        profile = select_dominant_clusters(clusters, config)
        profile.update({
            "district": props["ADM2_NAME"], "state": props["ADM1_NAME"],
            "adm2_code": props["ADM2_CODE"], "crop": config.crop_id,
        })
        write_profile(config, profile)
        ok_count += 1
        print(f"  {props['ADM2_NAME']}: {len(profile['clusters'])} dominant clusters, "
              f"{profile['coverage_actual']*100:.1f}% coverage")

    write_vectors_csv(config, feature_cols)
    print(f"\n{ok_count} district profile(s) written, {len(skipped)} skipped" +
          (f" ({', '.join(skipped)})" if skipped else "") + f" -> {profiles_path(config.crop_id)}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def _print_summary(profile: dict):
    print(f"\nDistrict: {profile['district']}")
    print(f"Crop: {profile['crop']}")
    print(f"Total pixels: {profile['total_pixel_count']}")
    print(f"Clusters generated: (dominant set) {len(profile['clusters'])}")
    print("\nDominant clusters:")
    for c in profile["clusters"]:
        print(f"  Cluster {c['cluster_id']}: {c['area_fraction']*100:.1f}%")
    print(f"\nCoverage: {profile['coverage_actual']*100:.1f}% (target {profile['coverage_target']*100:.0f}%)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--crop", required=True, help="Path to a crop JSON with a soil_vector_config block.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--district", help="Run one district (ADM2_NAME), e.g. 'Cuttack'.")
    group.add_argument("--districts", help="Run a comma-separated batch of districts, e.g. 'Cuttack,Ludhiana,Kachchh'.")
    group.add_argument("--all", action="store_true", help="Run every India district.")
    parser.add_argument("--recompute-norm-stats", action="store_true")
    parser.add_argument("--max-training-pixels", type=int, default=DEFAULT_MAX_TRAINING_PIXELS)
    parser.add_argument("--submit", action="store_true",
                         help="Submit an async GEE batch task for the selected scope instead of "
                              "running synchronously — computes on Google's servers, check later with --check.")
    parser.add_argument("--check", action="store_true",
                         help="Check a previously --submit'ted task; downloads + writes profiles if COMPLETED.")
    args = parser.parse_args()

    config = load_soil_vector_config(args.crop)
    ee = _init_ee()

    if args.check:
        check_batch_export(ee, config, is_test=not args.all)
        return

    image, feature_cols = _build_feature_image(ee, config)
    stats = get_norm_stats(ee, config, image, feature_cols, force=args.recompute_norm_stats)
    image_norm = _normalize_image(ee, image, feature_cols, stats)

    if args.submit:
        if args.all:
            submit_batch_export(ee, config, image, image_norm, feature_cols,
                                 district_names=None, max_training_pixels=args.max_training_pixels)
        else:
            names = [args.district] if args.district else [n.strip() for n in args.districts.split(",") if n.strip()]
            submit_batch_export(ee, config, image, image_norm, feature_cols,
                                 district_names=names, max_training_pixels=args.max_training_pixels)
        return

    roster = list_districts(ee)

    def resolve(name: str) -> dict | None:
        matches = [d for d in roster if d["ADM2_NAME"] == name]
        if not matches:
            print(f"[ERROR] No district named {name!r} found in {DISTRICTS_FC} (India).")
            return None
        if len(matches) > 1:
            print(f"[WARN] {len(matches)} districts named {name!r} — using the first "
                  f"({matches[0]['ADM1_NAME']}). Others: {[m['ADM1_NAME'] for m in matches[1:]]}")
        return matches[0]

    if args.district:
        d = resolve(args.district)
        if d is None:
            sys.exit(1)
        targets = [d]
    elif args.districts:
        names = [n.strip() for n in args.districts.split(",") if n.strip()]
        targets = [d for d in (resolve(n) for n in names) if d is not None]
        if not targets:
            sys.exit(1)
    else:
        targets = roster

    for i, district in enumerate(targets, start=1):
        print(f"\n[{i}/{len(targets)}] {district['ADM2_NAME']} ({district['ADM1_NAME']}) ...")
        try:
            profile = build_district_profile(ee, config, image, image_norm, feature_cols, district, args.max_training_pixels)
        except Exception as exc:
            print(f"  [ERROR] {district['ADM2_NAME']}: {exc}")
            continue
        write_profile(config, profile)
        _print_summary(profile)

    write_vectors_csv(config, feature_cols)
    print(f"\nSoil profile(s) written to: {profiles_path(config.crop_id)}")


if __name__ == "__main__":
    main()
