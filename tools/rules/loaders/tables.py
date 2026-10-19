"""Generic table loaders — a new dataset in one of these shapes needs no Python.

csv_vector    one row per (district, year, onset offset). The path is a
              template over {year} {offset} {crop} {duration} {season}; when it
              has no {year}/{offset}, set "year_column"/"offset_column" instead.
csv_district  one row per district. CSV, or a JSON list of objects (set
              "records" to the key holding the list when the file is an object).

Both match the district on "key" (default ADM2_CODE) and read each variable
from the column named by its "column" (default: the variable's own name).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Optional

from ..engine import RuleError
from . import REPO_ROOT, Source, as_int, as_number, district_code, template_fields


def _resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else REPO_ROOT / p


def _records(path: Path, records_key: Optional[str]) -> list[dict]:
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if records_key:
            data = data[records_key]
        return [r for r in data if isinstance(r, dict)]
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _key_value(record: dict, key: str) -> Optional[str]:
    raw = record.get(key)
    if raw is None or str(raw).strip() == "":
        return None
    as_code = as_int(raw)
    return str(as_code) if as_code is not None else str(raw).strip()


class _TableSource(Source):
    """Shared: path templating, file cache, district matching, column lookup."""

    def __init__(self, decl: dict, where: str = "<source>"):
        super().__init__(decl, where)
        self.path_template: str = decl["path"]
        self.key: str = decl.get("key", "ADM2_CODE")
        self._tables: dict[Path, Optional[dict]] = {}

    @classmethod
    def validate(cls, raw: dict, where: str) -> None:
        if not isinstance(raw.get("path"), str) or not raw["path"]:
            raise RuleError(f"{where}: loader {raw['loader']!r} needs 'path'")
        if not raw.get("provides"):
            raise RuleError(f"{where}: loader {raw['loader']!r} needs a non-empty 'provides'")

    def _path(self, row: dict, config) -> Optional[Path]:
        try:
            return _resolve(self.path_template.format(**template_fields(row, config)))
        except KeyError:
            return None   # the template needs the crop config and none was given

    def _index(self, record: dict) -> Any:
        return _key_value(record, self.key)

    def _table(self, path: Optional[Path]) -> Optional[dict]:
        if path is None:
            return None
        if path not in self._tables:
            if not path.exists():
                self._tables[path] = None
            else:
                table: dict = {}
                for record in _records(path, self.decl.get("records")):
                    index = self._index(record)
                    if index is not None:
                        table[index] = record
                self._tables[path] = table
        return self._tables[path]

    def _row_index(self, row: dict) -> Any:
        return district_code(row) if self.key == "ADM2_CODE" else _key_value(row, self.key)

    def value(self, variable: str, row: dict, config) -> Any:
        table = self._table(self._path(row, config))
        record = table.get(self._row_index(row)) if table else None
        if record is None:
            return None
        column = (self.decl["provides"].get(variable) or {}).get("column", variable)
        return as_number(record.get(column))


class CsvVectorSource(_TableSource):
    def __init__(self, decl: dict, where: str = "<source>"):
        super().__init__(decl, where)
        self.year_column: Optional[str] = decl.get("year_column")
        self.offset_column: Optional[str] = decl.get("offset_column")

    def _index(self, record: dict) -> Any:
        district = _key_value(record, self.key)
        if district is None:
            return None
        parts: list = [district]
        if self.year_column:
            parts.append(as_int(record.get(self.year_column)))
        if self.offset_column:
            parts.append(as_int(record.get(self.offset_column)))
        return tuple(parts)

    def _row_index(self, row: dict) -> Any:
        parts: list = [super()._row_index(row)]
        if self.year_column:
            parts.append(as_int(row.get("year")))
        if self.offset_column:
            parts.append(as_int(row.get("onset_offset")))
        return tuple(parts)

    def unavailable_reason(self, config) -> Optional[str]:
        # No files at all match the template, whatever the year/offset.
        pattern = self.path_template
        fields = template_fields({}, config)
        for name in ("year", "offset"):
            pattern = pattern.replace("{" + name + "}", "*")
        try:
            pattern = pattern.format(**{k: v for k, v in fields.items() if v is not None})
        except KeyError:
            return None
        root = _resolve(pattern)
        if any(root.parent.glob(root.name)):
            return None
        return f"no file matches {pattern}"


class CsvDistrictSource(_TableSource):
    def __init__(self, decl: dict, where: str = "<source>"):
        super().__init__(decl, where)
        self.grain = "district"

    def unavailable_reason(self, config) -> Optional[str]:
        path = self._path({}, config)
        if path is None or path.exists():
            return None
        return f"file not found: {path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path}"
