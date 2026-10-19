# Soil Cluster Vectors — command reference

GEE-native, per-crop district soil clustering (SoilGrids ISRIC). This is the
**vectors-only** pipeline — no similarity scoring, no applicant/village
vectors, no web endpoints yet (those are deferred to a later round; see
`docs/presentation.html`'s soil slides for the current scope, design, and a
real worked example).

**Status:** `rice_short_kharif` full run complete — 572/573 districts, 1,126
cluster rows (only Mumbai City skipped, no natural soil pixels).

All commands run from the repo root (`agri-doc-parser/`), using the `agri`
conda env (`earthengine-api`, `pymongo`, `pandas` — no rasterio/scikit-learn,
clustering runs entirely on Google Earth Engine's servers).

```
C:\Users\shres\miniconda3\envs\agri\python.exe -m tools.soilgrids.cluster_soil ...
```

(shortened to `python -m tools.soilgrids.cluster_soil ...` below)

---

## 0. One-time setup

Nothing to build ahead of time — `cluster_soil.py` builds the crop's SoilGrids
feature image and normalization stats on first use, per crop. Just make sure
`ee.Initialize()` can authenticate (`ee.Authenticate()` runs automatically on
first failure) and the GEE project (`agri-503112`) has Earth Engine enabled.

## 1. Crop config — `soil_vector_config`

Every crop JSON that wants soil vectors needs a `soil_vector_config` block
(see `tools/era5/crops/rice_short_kharif.json` for a filled-in example).
No code change needed to add a new crop or tweak an existing one — edit the
JSON directly:

```json
"soil_vector_config": {
  "properties": {
    "clay":     { "depths": ["0-5cm", "5-15cm", "15-30cm"], "weight": 1.0 },
    "silt":     { "depths": ["0-5cm", "5-15cm", "15-30cm"], "weight": 1.0 },
    "sand":     { "depths": ["0-5cm", "5-15cm", "15-30cm"], "weight": 1.0 },
    "phh2o":    { "depths": ["0-5cm", "5-15cm", "15-30cm"], "weight": 1.0 },
    "soc":      { "depths": ["0-5cm", "5-15cm"],            "weight": 0.8 },
    "nitrogen": { "depths": ["0-5cm", "5-15cm"],            "weight": 0.7 },
    "cec":      { "depths": ["0-5cm", "5-15cm"],            "weight": 0.6 },
    "bdod":     { "depths": ["0-5cm", "5-15cm"],            "weight": 0.5 }
  },
  "clustering": {
    "algorithm": "wekaCascadeKMeans",
    "k_min": 2,
    "k_max": 8,
    "seed": 42
  },
  "representation": {
    "dominant_coverage": 0.75,
    "min_clusters": 1,
    "max_clusters": 5
  }
}
```

Valid `properties` keys (SoilGrids ISRIC v2.0, confirmed live against GEE band
metadata): `clay`, `sand`, `silt`, `soc`, `phh2o`, `nitrogen`, `cec`, `bdod`.
Valid `depths` values: `0-5cm`, `5-15cm`, `15-30cm`, `30-60cm`, `60-100cm`,
`100-200cm`. `weight` is stored but **not** used by clustering — it's
reserved for a future similarity-scoring stage; clustering treats all
selected, normalized features equally.

`clustering.algorithm` is any `ee.Clusterer.weka*` name (`wekaKMeans`,
`wekaCascadeKMeans`, `wekaXMeans`, `wekaCobweb`, `wekaLVQ`) —
`wekaCascadeKMeans` auto-selects K within `[k_min, k_max]` and is the
default; it substitutes for silhouette-based K selection (GEE has no native
silhouette score).

## 1a. Normalization formula

Every selected feature is rescaled with a robust (outlier-resistant)
statistic — median and interquartile range — **not** min-max or z-score,
before clustering:

```
norm(x) = (x - median) / IQR
    where IQR = P75 - P25
```

`median`, `P25`, `P75` are computed **once per crop** (not per district) via
`ee.Reducer.percentile([25, 50, 75])` over an India-wide bounding box, then
cached to `soil/cache/{crop}_norm_stats.json` and reused for every district —
this is what keeps cluster centroids comparable across districts. See
`get_norm_stats()` / `_compute_norm_stats()` in `cluster_soil.py`.

Worked example (`rice_short_kharif`, `clay_0_5`): `median = 27.6005`,
`IQR = 10.7488`. Nagpur's cluster 0 raw `clay_0_5 = 44.5991` →
`norm = (44.5991 - 27.6005) / 10.7488 = 1.5814`, matching the value stored in
`district_soil_profiles.json`'s `centroid_normalized.clay_0_5` for that
cluster exactly.

`centroid_raw` and `centroid_normalized` are both stored per cluster in the
output — raw for interpretability (real units, e.g. clay in %), normalized
for anything that needs comparable scales (e.g. a future distance-based
similarity stage).

## 2. Two ways to run: synchronous or async batch

### 2a. Synchronous (single/few districts — good for testing)

Blocks locally; ~60–90s per district (all GEE-side compute + network
round-trips — confirmed near-zero local CPU/`user` time). Fine for a handful
of districts, impractical for all 573 (~14 hours sequential).

```bash
# one district
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --district "Cuttack"

# a comma-separated batch, one process (avoids re-init overhead per district)
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --districts "Cuttack,Ludhiana,Kachchh"

# every district, synchronously (NOT recommended — see 2b)
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --all
```

Optional flags (apply to both sync and async modes):

```
--recompute-norm-stats     force-recompute the cached median/IQR normalization
                            stats for this crop (otherwise cached and reused)
--max-training-pixels N    pixel sample size used to TRAIN the clusterer per
                            district (default 5000) — the trained clusterer
                            is then applied to every pixel, not just the sample
```

**Don't raise `--max-training-pixels` casually — tested empirically, it does
not scale gracefully.** Training (`wekaCascadeKMeans` fitting K + centroid
positions) runs inside Weka's Java clusterer, not GEE's distributed raster
engine — it's an iterative, largely sequential algorithm, unlike
`reduceRegion`/`image.cluster()` (classification), which parallelize
regardless of district size. Live test on Bikaner (429,951 total pixels,
the largest district in the dataset):

| `--max-training-pixels` | Result | Time |
|---|---|---|
| 5,000 (default) | success | 15.8s |
| 50,000 | `Computation timed out` | ~10 min (hit GEE's compute budget) |

Not a proportional slowdown — a hard wall. 10x more training points didn't
cost ~10x more time, it failed outright. 5,000 is the validated default
across all 572 successfully clustered districts; don't assume a larger
value "just works slower" without testing on your largest district first
(synchronously, one district, timed — exactly as above).

### 2b. Async batch export (recommended for the full run)

Submits ONE `ee.batch.Export.table.toAsset` task that clusters every
requested district **entirely on Google's servers** via `districts_fc.map(...)`
— no local process needs to stay running or connected while it computes.

```bash
# submit — test batch (a name list becomes a separate *_test asset/task,
# safe to run without touching the eventual full-run asset)
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json \
    --districts "Cuttack,Ludhiana,Kachchh" --submit

# check status / download once COMPLETED — same scope flags as the submit
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json \
    --districts "Cuttack,Ludhiana,Kachchh" --check

# submit the REAL full run — all India districts
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --all --submit

# check back later (can be a different day / after a laptop restart —
# task state is cached to soil/cache/{crop}_export_task.json)
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --all --check
```

`--check` prints one of:
- `RUNNING` / `READY` — still computing on GEE, check back later
- `FAILED` — prints the GEE error message (`task.status()`)
- `COMPLETED` — downloads the result asset and writes/merges district
  profiles, same output as the synchronous path

Only one outstanding task per `(crop, test-or-full)` pair is tracked at a
time — submitting again overwrites the saved task state for that scope.

## 3. Outputs

Per crop, under `soil/vectors/{crop_id}/`:

| File | Contents |
|---|---|
| `district_soil_profiles.json` | one entry per district: `coverage_target`, `coverage_actual`, `total_pixel_count`, and a `clusters` list — each with `cluster_id`, `area_fraction`, `pixel_count`, `centroid_raw`, `centroid_normalized` |
| `district_soil_vectors.csv` | flattened, one row per `(district, cluster_id)` — regenerated in full from the JSON every run |

Plus, shared per crop under `soil/cache/`:

| File | Contents |
|---|---|
| `{crop}_norm_stats.json` | cached robust (median/IQR) normalization stats, fitted once over an India-wide bounding box |
| `{crop}_export_task.json` | last submitted full-run async task's description/asset id (for `--check`) |
| `{crop}_test_export_task.json` | same, for the last `--districts`/`--district` async test submission |

Both the synchronous and async paths write to the exact same
`district_soil_profiles.json` (merged by district name, so partial runs
accumulate rather than overwrite) and regenerate `district_soil_vectors.csv`
from the full merged JSON at the end of every run.

## 4. Re-running after a crop config change

If you edit a crop's `soil_vector_config.properties` (add/remove/change a
property or depth), the feature set changes, so:

```bash
python -m tools.soilgrids.cluster_soil --crop tools/era5/crops/rice_short_kharif.json --all --recompute-norm-stats --submit
```

`get_norm_stats()` also auto-detects a feature-set mismatch against the
cached stats file and recomputes automatically even without the flag — the
flag just forces it unconditionally.

Changing only `clustering`/`representation` (K range, coverage target, algo)
does **not** require `--recompute-norm-stats` — normalization is independent
of clustering/representation settings — but does require re-running
`cluster_soil.py` to regenerate the profiles with the new settings.

## 5. Known gaps (flagged, not fixed this round)

- A handful of district names in the source PVJ/applicant data won't match
  `FAO/GAUL/2015/level2`'s `ADM2_NAME` exactly (e.g. `Imphal East`,
  `Nicobars` — same class of mismatch the climate pipeline already handles
  via `tools/district_aliases.py`, not yet wired into this module).
  `--district`/`--districts` prints an error and skips unmatched names rather
  than failing the whole run.
- Applicant/village-level source vectors, soil similarity scoring, and the
  `/api/soil/*` web endpoints from the earlier (now-removed) mean-based
  pipeline do not exist yet in this design — deferred to a later round.
