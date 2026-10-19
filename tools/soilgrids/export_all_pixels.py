"""
Export EVERY SoilGrids pixel in India (~46M at 250 m) for a crop's feature
set as CSV, in batches, straight from Earth Engine to Google Drive — for
fitting the national clustering on all pixels instead of the ~95k stratified
sample (see national_cluster.py / fit_global.py).

Why Drive exports: getInfo()/getDownloadURL cap out at ~5,000 rows per call;
async Export.table tasks have no such cap and run on Google's servers (your
laptop can be off). Districts are packed into chunks of ~TARGET_ROWS pixels
(sizes known from the per-district profiles), one CSV per chunk.

Values are RAW SoilGrids integers (not divided by the ISRIC factor, not
normalized) — smaller files (~4 GB total) and lossless. The manifest written
next to the sample CSV records each column's ISRIC divisor, so the fitting
step converts to real units and applies the cached median/IQR normalization
(soil/cache/{crop}_norm_stats.json) — the same feature space the GEE Stage 2
classifier expects.

Usage:
    python -m tools.soilgrids.export_all_pixels --crop tools/era5/crops/rice_short_kharif.json --test     # 3 small districts, 1 task
    python -m tools.soilgrids.export_all_pixels --crop tools/era5/crops/rice_short_kharif.json --submit   # all chunks
    python -m tools.soilgrids.export_all_pixels --crop tools/era5/crops/rice_short_kharif.json --check    # task states
"""

from __future__ import annotations

import argparse
import json
import sys

from .config import DISTRICTS_FC, SOIL_SCALE, SOIL_PROPERTIES, GLOBAL_CLUSTERS_DIR, profiles_path
from .soil_vector_config import load_soil_vector_config, feature_col_name
from .cluster_soil import _init_ee

TARGET_ROWS = 2_000_000
TEST_DISTRICTS = ["Chandigarh", "Puri", "Nagpur"]


def manifest_path(crop_id: str):
    return GLOBAL_CLUSTERS_DIR / f"{crop_id}_pixels_manifest.json"


def build_raw_image(ee, config):
    """One band per (property, depth), RAW SoilGrids integers."""
    bands, cols, factors = [], [], {}
    for prop, spec in config.properties.items():
        src = ee.Image(f"projects/soilgrids-isric/{prop}_mean")
        for depth in spec.depths:
            col = feature_col_name(prop, depth)
            bands.append(src.select(f"{prop}_{depth}_mean").rename(col))
            cols.append(col)
            factors[col] = SOIL_PROPERTIES[prop]
    image = bands[0]
    for b in bands[1:]:
        image = image.addBands(b)
    return image, cols, factors


def load_district_sizes(config) -> list[dict]:
    path = profiles_path(config.crop_id)
    if not path.exists():
        print(f"[ERROR] {path} not found — needed only to size the export chunks.")
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        profiles = json.load(f)
    return [{"district": p["district"], "state": p["state"], "adm2_code": p["adm2_code"],
             "pixels": p["total_pixel_count"]} for p in profiles]


def pack_chunks(districts: list[dict], target_rows: int) -> list[list[dict]]:
    chunks, cur, cur_rows = [], [], 0
    for d in sorted(districts, key=lambda d: d["adm2_code"]):
        if cur and cur_rows + d["pixels"] > target_rows:
            chunks.append(cur)
            cur, cur_rows = [], 0
        cur.append(d)
        cur_rows += d["pixels"]
    if cur:
        chunks.append(cur)
    return chunks


def submit_chunk(ee, image, cols, config, chunk: list[dict], description: str, folder: str):
    codes = [d["adm2_code"] for d in chunk]
    districts = ee.FeatureCollection(DISTRICTS_FC).filter(ee.Filter.inList("ADM2_CODE", codes))

    def per_district(feat):
        pts = image.sample(region=feat.geometry(), scale=SOIL_SCALE, factor=1,
                            geometries=False, tileScale=4)
        return pts.map(lambda p: p.set("adm2_code", feat.get("ADM2_CODE")))

    all_pts = districts.map(per_district).flatten()
    task = ee.batch.Export.table.toDrive(
        collection=all_pts, description=description, folder=folder,
        fileNamePrefix=description, fileFormat="CSV", selectors=cols + ["adm2_code"],
    )
    task.start()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--crop", required=True)
    parser.add_argument("--test", action="store_true", help="One small task: " + ", ".join(TEST_DISTRICTS))
    parser.add_argument("--submit", action="store_true", help="Submit every chunk (all districts).")
    parser.add_argument("--check", action="store_true", help="Summarize task states.")
    parser.add_argument("--target-rows", type=int, default=TARGET_ROWS)
    args = parser.parse_args()

    config = load_soil_vector_config(args.crop)
    ee = _init_ee()
    folder = f"soil_pixels_{config.crop_id}"
    mpath = manifest_path(config.crop_id)

    if args.check:
        if not mpath.exists():
            print("No manifest — run --test or --submit first.")
            return
        manifest = json.load(open(mpath, encoding="utf-8"))
        wanted = {c["description"] for c in manifest["chunks"]}
        states = {}
        for t in ee.batch.Task.list():
            desc = t.config.get("description", "")
            if desc in wanted:
                states.setdefault(desc, t)
        counts = {}
        for desc in sorted(wanted):
            t = states.get(desc)
            st = t.state if t else "NOT FOUND"
            counts[st] = counts.get(st, 0) + 1
            if st not in ("COMPLETED", "RUNNING", "READY"):
                print(f"  {desc}: {st}" + (f" — {t.status().get('error_message')}" if t and st == "FAILED" else ""))
        print(f"Drive folder '{folder}': " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        return

    if not args.test and not args.submit:
        print("[ERROR] Pass --test, --submit or --check.")
        sys.exit(1)

    image, cols, factors = build_raw_image(ee, config)
    sizes = load_district_sizes(config)
    if args.test:
        chunks = [[d for d in sizes if d["district"] in TEST_DISTRICTS]]
        prefix = f"pixels_{config.crop_id}_TEST"
    else:
        chunks = pack_chunks(sizes, args.target_rows)
        prefix = f"pixels_{config.crop_id}"

    manifest = {
        "crop_id": config.crop_id, "drive_folder": folder, "feature_cols": cols,
        "isric_divisors": factors, "norm_stats": f"soil/cache/{config.crop_id}_norm_stats.json",
        "values": "raw SoilGrids integers; real = raw / isric_divisors[col]; then (real - median) / iqr",
        "chunks": [],
    }
    for i, chunk in enumerate(chunks, start=1):
        desc = f"{prefix}_{i:02d}"
        rows = sum(d["pixels"] for d in chunk)
        submit_chunk(ee, image, cols, config, chunk, desc, folder)
        manifest["chunks"].append({"description": desc, "n_districts": len(chunk),
                                    "expected_rows": rows, "adm2_codes": [d["adm2_code"] for d in chunk]})
        print(f"  submitted {desc}: {len(chunk)} districts, ~{rows:,} rows")

    mpath.parent.mkdir(parents=True, exist_ok=True)
    json.dump(manifest, open(mpath, "w", encoding="utf-8"), indent=2)
    print(f"\n{len(chunks)} task(s) submitted -> Google Drive folder '{folder}'. "
          f"Manifest: {mpath}\nCheck progress with --check.")


if __name__ == "__main__":
    main()
