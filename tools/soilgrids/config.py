"""
Shared constants for the SoilGrids GEE clustering pipeline.

Reuses the same district identity (FAO/GAUL/2015/level2, India filter) as the
ERA5 climate pipeline so district names line up exactly across both layers.
"""

from pathlib import Path

from ..era5.config import GEE_PROJECT, ASSET_ROOT  # noqa: F401
from ..era5.config import GAUL_DISTRICTS_FC as DISTRICTS_FC, GAUL_INDIA_FILTER as INDIA_FILTER  # noqa: F401

# Native SoilGrids resolution (metres)
SOIL_SCALE = 250

# ISRIC SoilGrids v2.0 property -> divisor that converts the raw scaled-integer
# band value to real units (e.g. clay is g/kg * 10 -> divide by 10 for %,
# nitrogen is cg/kg * 100 -> divide by 100 for g/kg). Same factors used by the
# now-removed v1 pipeline; verified against ISRIC's documented conversion
# table and live GEE band inspection.
SOIL_PROPERTIES: dict[str, float] = {
    "clay":     10,    # g/kg -> %
    "sand":     10,    # g/kg -> %
    "silt":     10,    # g/kg -> %
    "soc":      10,    # dg/kg -> g/kg
    "phh2o":    10,    # pH*10 -> pH
    "nitrogen": 100,   # cg/kg -> g/kg
    "cec":      10,    # mmol(c)/kg -> cmol(c)/kg
    "bdod":     100,   # cg/cm3 -> g/cm3
}

# All 6 SoilGrids depth intervals, in the exact suffix form GEE band names use
# (confirmed live: e.g. "clay_0-5cm_mean").
ALL_DEPTHS = ["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"]

# ── Paths ────────────────────────────────────────────────────────────────────
REPO_ROOT     = Path(__file__).resolve().parents[2]
SOIL_DATA_DIR = REPO_ROOT / "soil"
VECTORS_DIR   = SOIL_DATA_DIR / "vectors"    # soil/vectors/{crop_id}/...
CACHE_DIR     = SOIL_DATA_DIR / "cache"      # soil/cache/{crop_id}_norm_stats.json


def norm_stats_path(crop_id: str) -> Path:
    return CACHE_DIR / f"{crop_id}_norm_stats.json"


def profiles_path(crop_id: str) -> Path:
    return VECTORS_DIR / crop_id / "district_soil_profiles.json"


def vectors_csv_path(crop_id: str) -> Path:
    return VECTORS_DIR / crop_id / "district_soil_vectors.csv"


# ── Async batch export (Step 3-alt): GEE-side .map() over districts, so the
# whole clustering run happens on Google's servers — no local process needs
# to stay connected while it computes. See cluster_soil.py --submit/--check.

def soil_cluster_asset_id(crop_id: str, suffix: str = "") -> str:
    name = f"soil_clusters_{crop_id}" + (f"_{suffix}" if suffix else "")
    return f"{ASSET_ROOT}/{name}"


def task_state_path(crop_id: str, suffix: str = "") -> Path:
    name = crop_id + (f"_{suffix}" if suffix else "")
    return CACHE_DIR / f"{name}_export_task.json"


# ── National clustering (tools/soilgrids/national_cluster.py) ───────────────
# Separate output tree from the per-district pipeline above — additive, not a
# replacement (tools/soilgrids/cluster_soil.py stays untouched).
GLOBAL_CLUSTERS_DIR = SOIL_DATA_DIR / "global_clusters"


def national_sample_path(crop_id: str) -> Path:
    return GLOBAL_CLUSTERS_DIR / f"{crop_id}_sample_points.csv"


def national_centroids_path(crop_id: str) -> Path:
    return GLOBAL_CLUSTERS_DIR / f"{crop_id}_centroids.json"


def national_labels_path(crop_id: str) -> Path:
    return GLOBAL_CLUSTERS_DIR / f"{crop_id}_district_labels.json"


def national_labels_csv_path(crop_id: str) -> Path:
    return GLOBAL_CLUSTERS_DIR / f"{crop_id}_district_labels.csv"
