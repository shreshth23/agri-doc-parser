"""Sunrise and day length over each growth-stage window — computed, no download.

For every stage `sN` of the crop configuration this provides

    sN_day_length_h     mean day length over the stage window, hours
    sN_sunrise_ist_h    mean sunrise over the stage window, clock hours IST

The stage window is dated exactly as the climate features are: stage 1 starts
in week `monsoon_onset_week` of the row's year (week 1 = 1-7 Jan), and stage N
covers days day_start..day_end after that (from the crop config).

Position is the district's centroid. A row that already carries
`latitude_deg` / `longitude_deg` (say from a district-grain source) uses those.
"""

from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any, Optional

from . import Source, as_int, district_code

IST_OFFSET_MIN = 330
# Sun's centre 0.833 deg below the horizon: refraction + solar radius (NOAA).
SUNRISE_ZENITH_DEG = 90.833

_VARIABLE_RE = re.compile(r"(s\d+)_(day_length_h|sunrise_ist_h)")
_centroids: Optional[dict[str, tuple[float, float]]] = None
_centroids_error: Optional[str] = None


def district_latlon(code: Optional[str]) -> Optional[tuple[float, float]]:
    """(latitude, longitude) of a district centroid by ADM2_CODE.

    The one place that decides which boundary file positions come from — today
    the FAO GAUL shapes the climate data was built on. Point this at the SOI
    shapes when scoring moves to the SOI stage features."""
    global _centroids, _centroids_error
    if code is None:
        return None
    if _centroids is None:
        _centroids = {}
        try:
            from tools.pan_lookup import _geometry_stats, load_gaul_district_lookup
            for adm2_code, entry in load_gaul_district_lookup().items():
                point, _bbox = _geometry_stats(entry["geometry"])
                lon, lat = point["coordinates"]
                _centroids[str(adm2_code)] = (lat, lon)
        except (OSError, ValueError, KeyError) as exc:
            _centroids_error = f"district boundaries unavailable: {exc}"
    return _centroids.get(str(code))


def solar_day(day: date, lat_deg: float, lon_deg: float) -> Optional[tuple[float, float]]:
    """(day length in hours, sunrise in clock hours IST) — NOAA sunrise equation.
    None inside polar day/night (not reachable at Indian latitudes)."""
    gamma = 2 * math.pi / (366 if _is_leap(day.year) else 365) * (day.timetuple().tm_yday - 1)
    eqtime_min = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                           - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    lat = math.radians(lat_deg)
    cos_ha = (math.cos(math.radians(SUNRISE_ZENITH_DEG)) / (math.cos(lat) * math.cos(decl))
              - math.tan(lat) * math.tan(decl))
    if not -1.0 <= cos_ha <= 1.0:
        return None
    hour_angle_deg = math.degrees(math.acos(cos_ha))
    sunrise_utc_min = 720 - 4 * (lon_deg + hour_angle_deg) - eqtime_min
    return 8 * hour_angle_deg / 60, (sunrise_utc_min + IST_OFFSET_MIN) / 60


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


class SolarSource(Source):
    def __init__(self, decl: dict, where: str = "<source>"):
        super().__init__(decl, where)
        self._cache: dict[tuple, Optional[tuple[float, float]]] = {}

    def variables(self, config=None) -> dict[str, dict]:
        from .era5_stage import crop_configs
        out: dict[str, dict] = {}
        for cfg in ([config] if config is not None else crop_configs(self.crop)):
            for stage in cfg.stages:
                out[f"{stage.slug}_day_length_h"] = {
                    "unit": "h", "stage": stage.slug,
                    "description": f"Mean day length over the {stage.name} stage window"}
                out[f"{stage.slug}_sunrise_ist_h"] = {
                    "unit": "h IST", "stage": stage.slug,
                    "description": f"Mean sunrise (clock hours, IST) over the {stage.name} stage window"}
        return out

    def unavailable_reason(self, config) -> Optional[str]:
        return _centroids_error

    def _position(self, row: dict) -> Optional[tuple[float, float]]:
        lat, lon = row.get("latitude_deg"), row.get("longitude_deg")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            return float(lat), float(lon)
        return district_latlon(district_code(row))

    def _stage_means(self, slug: str, row: dict, config) -> Optional[tuple[float, float]]:
        stage = config.stage_by_slug.get(slug) if config is not None else None
        position = self._position(row)
        year, week = as_int(row.get("year")), as_int(row.get("monsoon_onset_week"))
        if stage is None or position is None or year is None or week is None:
            return None
        key = (position, year, week, stage.day_start, stage.day_end)
        if key not in self._cache:
            stage_one = date(year, 1, 1) + timedelta(days=(week - 1) * 7)
            days = [solar_day(stage_one + timedelta(days=d), *position)
                    for d in range(stage.day_start, stage.day_end + 1)]
            days = [d for d in days if d is not None]
            self._cache[key] = (
                (sum(d[0] for d in days) / len(days), sum(d[1] for d in days) / len(days)) if days else None)
        return self._cache[key]

    def value(self, variable: str, row: dict, config) -> Any:
        match = _VARIABLE_RE.fullmatch(variable)
        if not match:
            return None
        means = self._stage_means(match.group(1), row, config)
        if means is None:
            return None
        return round(means[0] if match.group(2) == "day_length_h" else means[1], 4)
