"""
SoilVectorConfig — loads the `soil_vector_config` block from a crop JSON
(e.g. tools/era5/crops/rice_short_kharif.json) and exposes it as a typed
dataclass.

This block controls which SoilGrids properties/depths feed a crop's district
clustering (Step 1 of the soil-vectors pipeline) — see cluster_soil.py.

Per-feature `weight` is stored here but intentionally NOT applied during
clustering (clustering treats all selected, normalized features equally);
weights are reserved for a later similarity-scoring stage that doesn't exist
yet in this round. Distance in feature space during clustering should not be
silently reshaped by crop-specific importance judgements.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FeatureSpec:
    depths: list[str]
    weight: float = 1.0


@dataclass
class ClusteringSpec:
    algorithm: str = "wekaCascadeKMeans"
    k_min: int = 2
    k_max: int = 8
    seed: int = 42


@dataclass
class RepresentationSpec:
    dominant_coverage: float = 0.75
    min_clusters: int = 1
    max_clusters: int = 5


@dataclass
class NationalClusterConfig:
    """Config for the national (shared-across-all-districts) clustering
    approach — see tools/soilgrids/national_cluster.py. Deliberately a
    separate shape from ClusteringSpec/RepresentationSpec above: those model
    "pick a dominant *set* of locally-fit clusters per district"; this models
    "fit ONE clusterer over a national sample, then label each district by
    whichever shared cluster has the most pixels in it" (a single argmax,
    not a coverage-target set)."""
    points_per_district: int = 175
    k_min: int = 10
    k_max: int = 40
    k_step: int = 2
    criterion: str = "calinski_harabasz"   # or "davies_bouldin"
    seed: int = 42


@dataclass
class SoilVectorConfig:
    crop_id: str                       # filename stem, e.g. "rice_short_kharif"
    crop: str
    duration_class: str
    properties: dict[str, FeatureSpec] = field(default_factory=dict)
    clustering: ClusteringSpec = field(default_factory=ClusteringSpec)
    representation: RepresentationSpec = field(default_factory=RepresentationSpec)
    national_cluster: NationalClusterConfig | None = None

    @property
    def feature_cols(self) -> list[str]:
        """Output column names in stable order, e.g. clay_0_5, clay_5_15, ..."""
        cols = []
        for prop, spec in self.properties.items():
            for depth in spec.depths:
                cols.append(feature_col_name(prop, depth))
        return cols


def feature_col_name(prop: str, depth: str) -> str:
    """'clay', '0-5cm' -> 'clay_0_5'"""
    return f"{prop}_{depth.replace('cm', '').replace('-', '_')}"


def load_soil_vector_config(path: str | Path) -> SoilVectorConfig:
    path = Path(path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    block = data.get("soil_vector_config")
    if not block:
        raise ValueError(f"{path} has no soil_vector_config block.")

    properties = {
        prop: FeatureSpec(depths=spec["depths"], weight=spec.get("weight", 1.0))
        for prop, spec in block["properties"].items()
    }
    clustering = ClusteringSpec(**block.get("clustering", {}))
    representation = RepresentationSpec(**block.get("representation", {}))
    national_block = data.get("national_cluster_config")
    national_cluster = NationalClusterConfig(**national_block) if national_block else None

    return SoilVectorConfig(
        crop_id=path.stem,
        crop=data["crop"],
        duration_class=data["duration_class"],
        properties=properties,
        clustering=clustering,
        representation=representation,
        national_cluster=national_cluster,
    )
