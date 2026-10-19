"""
Loaders: the Python that reads a source. This package is the only code that
knows a dataset's shape.

A source is declared in JSON — common/sources/*.json for every crop,
crops/<crop>/sources/*.json for one crop — giving its id, the loader that reads
it, its grain and the variables it provides. Adding a dataset in a standard
shape is a JSON file only; Python is needed only for a new *kind* of loader.

    grain "vector"    one value per (district, year, onset offset)
    grain "district"  one static value per district

    {
      "id": "era5_hourly_morning",
      "loader": "csv_vector",              // a key of LOADERS below
      "grain": "vector", "kind": "climate",
      "path": "era5/hourly_stage/morning_{year}_{duration}_{crop}_on{offset}.csv",
      "key": "ADM2_CODE",                  // column that identifies the district
      "provides": { "s5_morning_temp_max_C": { "unit": "C", "description": "…" } }
    }

A loader fills one variable on one base row (an ERA5 stage-feature row, which
carries ADM2_CODE, ADM2_NAME, year, onset_offset, monsoon_onset_week). A source
with no data is not an error: its variables are None, and `unavailable_reason`
says why.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from ..engine import RuleError, _check_id

REPO_ROOT = Path(__file__).resolve().parents[3]
GRAINS = {"vector", "district"}


class Source:
    """Base loader. Subclasses override `variables` and `value`."""

    is_base = False   # True only for the source the frame's rows come from

    def __init__(self, decl: dict, where: str = "<source>"):
        self.decl = decl
        self.where = where
        self.id: str = decl["id"]
        self.grain: str = decl.get("grain", "vector")
        self.kind: str = decl.get("kind", "data")
        self.name: str = decl.get("name", self.id)
        self.crop: Optional[str] = None   # the crop whose catalogue this source was loaded for

    @classmethod
    def validate(cls, raw: dict, where: str) -> None:
        """Loader-specific checks on the declaration (raise RuleError)."""

    def variables(self, config=None) -> dict[str, dict]:
        """{variable: metadata} this source provides for a crop config (None = any)."""
        return dict(self.decl.get("provides") or {})

    def depends_on(self, variable: str) -> set[str]:
        """Other variables that must be on the row before this one can be filled."""
        return set()

    def value(self, variable: str, row: dict, config) -> Any:
        raise NotImplementedError

    def unavailable_reason(self, config) -> Optional[str]:
        """Why this source has no data at all for this config, or None if it has."""
        return None


def district_code(row: dict) -> Optional[str]:
    """ADM2_CODE as a plain integer string ('17554'), however the row stores it."""
    raw = row.get("ADM2_CODE")
    if raw is None or raw == "":
        return None
    try:
        return str(int(float(raw)))
    except (TypeError, ValueError):
        return str(raw).strip()


def as_int(value: Any) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def as_number(value: Any) -> Any:
    """CSV cell -> float where it parses, None when empty, else the text."""
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in ("", "null", "none", "nan"):
        return None
    try:
        return float(text)
    except ValueError:
        return text


def template_fields(row: dict, config) -> dict[str, Any]:
    """Placeholders a source path may use."""
    fields = {"year": as_int(row.get("year")), "offset": as_int(row.get("onset_offset"))}
    if config is not None:
        fields.update(crop=config.crop.lower(), duration=config.duration_class.lower(), season=config.season.lower())
    return fields


from .era5_stage import Era5StageSource  # noqa: E402
from .tables import CsvDistrictSource, CsvVectorSource  # noqa: E402
from .expr import ExprSource  # noqa: E402
from .solar import SolarSource  # noqa: E402

LOADERS: dict[str, type[Source]] = {
    "era5_stage": Era5StageSource,
    "csv_vector": CsvVectorSource,
    "csv_district": CsvDistrictSource,
    "expr": ExprSource,
    "solar": SolarSource,
}


def validate_source(raw: dict, source: str = "<source>") -> None:
    _check_id(raw, source, "source")
    if raw.get("loader") not in LOADERS:
        raise RuleError(f"{source}: 'loader' must be one of {sorted(LOADERS)}")
    if raw.get("grain", "vector") not in GRAINS:
        raise RuleError(f"{source}: 'grain' must be one of {sorted(GRAINS)}")
    provides = raw.get("provides", {})
    if not isinstance(provides, dict):
        raise RuleError(f"{source}: 'provides' must be an object of variable name -> metadata")
    LOADERS[raw["loader"]].validate(raw, source)


def load_sources(directory: Path | str, *, crop: Optional[str] = None, prefix: str = "sources") -> dict[str, Source]:
    """{source_id: Source} for every *.json in the directory (validated).
    `prefix` is the folder as error messages should name it."""
    out: dict[str, Source] = {}
    for path in sorted(Path(directory).glob("*.json")):
        where = f"{prefix}/{path.name}"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuleError(f"{where}: invalid JSON ({exc})") from exc
        validate_source(raw, where)
        if raw["id"] in out:
            raise RuleError(f"{where}: duplicate source id {raw['id']!r}")
        out[raw["id"]] = LOADERS[raw["loader"]](raw, where)
        out[raw["id"]].crop = crop
    return out
