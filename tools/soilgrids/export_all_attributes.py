"""
Export EVERY SoilGrids attribute for EVERY pixel in India as CSV, in batches,
straight from Earth Engine to Google Drive — once, for all crops.

export_all_pixels.py exports only one crop's feature columns, so each new crop
means another ~46M-row export. This one is crop-independent: all 11 SoilGrids
properties at every depth (61 columns), plus the pixel's lon/lat and the
district it falls in. Each crop then picks its own columns locally.

One row per 250 m pixel:
    61 soil columns   clay_0_5 ... ocd_100_200, ocs_0_30   RAW SoilGrids integers
    lon, lat          pixel centre, 5 decimals
    adm2_code         LGD district code (SOI districts, see era5/config.py districts_fc)

A pixel is kept when its topsoil clay value exists. Any other column missing
for that pixel is written as NODATA (-32768) rather than dropping the row.

The manifest (soil/all_pixels_soi_manifest.json) records the column list, each
column's divisor to real units (real = raw / divisor), the district roster and
the chunk list, so later local steps never need Earth Engine.

Usage:
    python -m tools.soilgrids.export_all_attributes --sample    # print 5 rows, no export
    python -m tools.soilgrids.export_all_attributes --test      # 3 small districts, 1 task
    python -m tools.soilgrids.export_all_attributes --submit    # all chunks
    python -m tools.soilgrids.export_all_attributes --check     # task states
    python -m tools.soilgrids.export_all_attributes --only 2 7  # resubmit chunks 02 and 07 from the manifest
"""

from __future__ import annotations

import argparse
import json
import sys

from ..era5.config import DISTRICTS_FC, districts_fc
from .config import SOIL_SCALE, SOIL_PROPERTIES, ALL_DEPTHS, SOIL_DATA_DIR
from .soil_vector_config import feature_col_name
from .cluster_soil import _init_ee
from .export_all_pixels import pack_chunks

# Properties SoilGrids has beyond the 8 the crop configs know (same raw -> real
# convention as SOIL_PROPERTIES).
EXTRA_PROPERTIES: dict[str, float] = {
    "cfvo": 10,   # cm3/dm3 -> cm3/100cm3 (vol %)
    "ocd":  10,   # hg/m3 -> kg/m3
    "ocs":  10,   # t/ha -> kg/m2
}
OCS_DEPTHS = ["0-30cm"]   # carbon stock exists for this one interval only

NODATA = -32768
TARGET_ROWS = 2_000_000
TEST_DISTRICTS = ["Chandigarh", "Puri", "Nagpur"]
# A district above this many pixels is sampled tile by tile: one sample() over
# all of Leh (~2.4M pixels x 63 bands) fails with "Computed value is too large".
TILED_ABOVE_PIXELS = 300_000
TILE_M = 100_000
DRIVE_FOLDER = "soil_pixels_all_soi"
FILE_PREFIX = "soilgrids_all_soi"


def manifest_path(test: bool = False):
    return SOIL_DATA_DIR / ("all_pixels_soi_test_manifest.json" if test else "all_pixels_soi_manifest.json")


def build_all_image(ee):
    """Every (property, depth) band as raw integers, plus lon/lat.
    Returns (image, columns, divisors, native SoilGrids projection)."""
    divisors_by_prop = {**SOIL_PROPERTIES, **EXTRA_PROPERTIES}
    bands, cols, divisors = [], [], {}
    for prop, divisor in divisors_by_prop.items():
        src = ee.Image(f"projects/soilgrids-isric/{prop}_mean")
        for depth in (OCS_DEPTHS if prop == "ocs" else ALL_DEPTHS):
            col = feature_col_name(prop, depth)
            bands.append(src.select(f"{prop}_{depth}_mean").rename(col))
            cols.append(col)
            divisors[col] = divisor
    soil = ee.Image.cat(bands)

    has_topsoil = soil.select("clay_0_5").mask()
    soil = soil.unmask(NODATA).updateMask(has_topsoil)

    lonlat = ee.Image.pixelLonLat().multiply(1e5).round().divide(1e5).rename(["lon", "lat"])
    projection = ee.Image("projects/soilgrids-isric/clay_mean").projection()
    return soil.addBands(lonlat), cols + ["lon", "lat"], divisors, projection


def sample_district(image, projection, feat):
    """Every pixel of one district, tagged with its code. The projection is
    passed explicitly: with the lon/lat bands added the image no longer has a
    single default projection, and sampling must stay on the SoilGrids grid."""
    pts = image.sample(region=feat.geometry(), scale=SOIL_SCALE, projection=projection,
                        geometries=False, tileScale=4)
    return pts.map(lambda p: p.set("adm2_code", feat.get("ADM2_CODE")))


def sample_district_tiled(ee, image, projection, feat, tile_m: int = TILE_M):
    """Same rows as sample_district, gathered one grid cell at a time. Cells
    are whole multiples of the pixel size on the SoilGrids grid, so every
    pixel centre falls in exactly one cell."""
    geom = feat.geometry()

    def per_cell(cell):
        region = cell.geometry().intersection(geom, ee.ErrorMargin(1))
        return image.sample(region=region, scale=SOIL_SCALE, projection=projection,
                            geometries=False, tileScale=4)

    pts = geom.coveringGrid(projection.atScale(tile_m)).map(per_cell).flatten()
    return pts.map(lambda p: p.set("adm2_code", feat.get("ADM2_CODE")))


def load_roster(ee) -> list[dict]:
    """[{adm2_code, district, state, pixels}] — pixels is an upper bound from
    the SOI asset's own Shape_Area (m2), used only to size the export chunks."""
    names = districts_fc(ee).select(["ADM1_NAME", "ADM2_NAME", "ADM2_CODE"], None, False).getInfo()["features"]
    areas = (ee.FeatureCollection(DISTRICTS_FC)
               .filter(ee.Filter.neq("DISTRICT_L", ""))
               .select(["DISTRICT_L", "Shape_Area"], None, False).getInfo()["features"])
    area_by_code = {int(f["properties"]["DISTRICT_L"]): f["properties"]["Shape_Area"] for f in areas}
    roster = []
    for f in names:
        p = f["properties"]
        code = int(p["ADM2_CODE"])
        roster.append({"adm2_code": code, "district": p["ADM2_NAME"], "state": p["ADM1_NAME"],
                       "pixels": int(area_by_code[code] / SOIL_SCALE ** 2)})
    return roster


def submit_chunk(ee, image, cols, projection, chunk: list[dict], description: str):
    codes = [d["adm2_code"] for d in chunk]
    districts = districts_fc(ee).filter(ee.Filter.inList("ADM2_CODE", codes))
    if any(d["pixels"] > TILED_ABOVE_PIXELS for d in chunk):
        all_pts = districts.map(lambda feat: sample_district_tiled(ee, image, projection, feat)).flatten()
    else:
        all_pts = districts.map(lambda feat: sample_district(image, projection, feat)).flatten()
    task = ee.batch.Export.table.toDrive(
        collection=all_pts, description=description, folder=DRIVE_FOLDER,
        fileNamePrefix=description, fileFormat="CSV", selectors=cols + ["adm2_code"],
    )
    task.start()


def print_sample(ee, image, cols, projection):
    feat = districts_fc(ee).filter(ee.Filter.eq("ADM2_NAME", TEST_DISTRICTS[0])).first()
    rows = sample_district(image, projection, feat).limit(5).getInfo()["features"]
    print(f"{len(cols) + 1} columns: {', '.join(cols + ['adm2_code'])}\n")
    for r in rows:
        p = r["properties"]
        print({c: p.get(c) for c in ["clay_0_5", "soc_100_200", "cfvo_0_5", "ocs_0_30", "lon", "lat", "adm2_code"]},
              f"| {sum(1 for c in cols if c in p)} of {len(cols)} columns present")


def check(ee, test: bool):
    mpath = manifest_path(test)
    if not mpath.exists():
        print(f"No manifest at {mpath} — run --test or --submit first.")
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
    print(f"Drive folder '{DRIVE_FOLDER}': " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sample", action="store_true", help="Print 5 rows from one district; no export.")
    parser.add_argument("--test", action="store_true", help="One small task: " + ", ".join(TEST_DISTRICTS))
    parser.add_argument("--submit", action="store_true", help="Submit every chunk (all districts).")
    parser.add_argument("--check", action="store_true", help="Summarize task states (add --test for the test task).")
    parser.add_argument("--only", type=int, nargs="+", metavar="N",
                        help="Resubmit just these chunk numbers from the existing manifest.")
    parser.add_argument("--target-rows", type=int, default=TARGET_ROWS)
    args = parser.parse_args()

    ee = _init_ee()

    if args.check:
        check(ee, args.test)
        return
    if not (args.sample or args.test or args.submit or args.only):
        print("[ERROR] Pass --sample, --test, --submit, --only or --check.")
        sys.exit(1)

    image, cols, divisors, projection = build_all_image(ee)
    if args.sample:
        print_sample(ee, image, cols, projection)
        return

    roster = load_roster(ee)
    if args.only:
        manifest = json.load(open(manifest_path(), encoding="utf-8"))
        by_code = {d["adm2_code"]: d for d in roster}
        for n in args.only:
            entry = manifest["chunks"][n - 1]
            submit_chunk(ee, image, cols, projection, [by_code[c] for c in entry["adm2_codes"]], entry["description"])
            print(f"  resubmitted {entry['description']}: {entry['n_districts']} districts")
        return
    if args.test:
        chunks = [[d for d in roster if d["district"] in TEST_DISTRICTS]]
        prefix = f"{FILE_PREFIX}_TEST"
    else:
        chunks = pack_chunks(roster, args.target_rows)
        prefix = FILE_PREFIX

    manifest = {
        "districts_fc": DISTRICTS_FC, "drive_folder": DRIVE_FOLDER,
        "columns": cols + ["adm2_code"], "divisors": divisors, "nodata": NODATA,
        "values": "raw SoilGrids integers; real = raw / divisors[col]; nodata = column missing for that pixel",
        "districts": [{k: d[k] for k in ("adm2_code", "district", "state")} for d in roster],
        "chunks": [],
    }
    for i, chunk in enumerate(chunks, start=1):
        desc = f"{prefix}_{i:02d}"
        rows = sum(d["pixels"] for d in chunk)
        submit_chunk(ee, image, cols, projection, chunk, desc)
        manifest["chunks"].append({"description": desc, "n_districts": len(chunk),
                                    "max_rows": rows, "adm2_codes": [d["adm2_code"] for d in chunk]})
        print(f"  submitted {desc}: {len(chunk)} districts, up to {rows:,} rows")

    mpath = manifest_path(args.test)
    mpath.parent.mkdir(parents=True, exist_ok=True)
    json.dump(manifest, open(mpath, "w", encoding="utf-8"), indent=2)
    print(f"\n{len(chunks)} task(s) submitted -> Google Drive folder '{DRIVE_FOLDER}'. "
          f"Manifest: {mpath}\nCheck progress with --check.")


if __name__ == "__main__":
    main()
