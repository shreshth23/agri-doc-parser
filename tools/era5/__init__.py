"""ERA5 climate data pipeline — GEE asset creation and local suitability vectors."""
from .aggregate import load_era5_daily, aggregate_weekly
from .crop_config import load_config, CropConfig, classify_duration
from .build_stage_vectors import build_all as build_stage_features, load_weekly_csv
from .suitability_vector import build_all as build_suitability_vectors, normalize_vectors

__all__ = [
    "load_era5_daily", "aggregate_weekly",
    "load_config", "CropConfig", "classify_duration",
    "build_stage_features", "load_weekly_csv",
    "build_suitability_vectors", "normalize_vectors",
]
