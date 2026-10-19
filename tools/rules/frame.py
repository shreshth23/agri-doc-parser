"""
A district's FRAME: its vector rows (one per year x onset-offset) with every
variable a signal asks for joined on.

The rows start as the ERA5 stage-feature rows (the base source). Any other
variable — a derived column, a second dataset keyed by district/year/offset, a
static per-district value, something computed on the fly — is filled in by the
source that provides it, only when a signal needs it.

Nothing is defaulted: a variable no source can supply stays None on every row,
and `notes` says why.
"""

from __future__ import annotations

from typing import Any, Optional


class Frame:
    def __init__(self, rows: list[dict], *, config=None, catalog=None, district: Optional[str] = None):
        # Copied: the base rows come from a process-wide CSV cache.
        self.rows = [dict(r) for r in rows]
        self.config = config
        self.catalog = catalog
        self.district = district
        self.source_ids: dict[str, str] = {}   # variable -> id of the source that supplied it
        self.notes: dict[str, str] = {}        # variable -> why it has no data
        self.cache: dict[str, Any] = {}        # signal results, see engine._bind_signal
        self._ensured: set[str] = set()

    def ensure(self, variables) -> None:
        """Make sure every named variable is a column on every row."""
        for var in variables:
            if var in self._ensured:
                continue
            self._ensured.add(var)
            source = self.catalog.source_of(var, self.config) if self.catalog else None
            if source is None:
                self.notes[var] = "no source provides this variable for this crop configuration"
                for row in self.rows:
                    row.setdefault(var, None)
                continue
            self.source_ids[var] = source.id
            if source.is_base:
                continue
            self.ensure(source.depends_on(var))
            for row in self.rows:
                if row.get(var) is None:
                    row[var] = source.value(var, row, self.config)
            reason = source.unavailable_reason(self.config)
            if reason:
                self.notes[var] = f"no data from source {source.id} ({reason})"

    def coverage(self, variable: str) -> tuple[int, int]:
        """(rows with a value, rows) for one variable."""
        return sum(1 for r in self.rows if r.get(variable) is not None), len(self.rows)


def as_frame(vectors, *, config=None, catalog=None) -> Optional[Frame]:
    """A Frame as-is, a list of rows wrapped into one, None as None."""
    if vectors is None or isinstance(vectors, Frame):
        return vectors
    return Frame(vectors, config=config, catalog=catalog)


def build_frame(district: str, years: list[int], config, *, catalog=None,
                available_years: Optional[set[int]] = None) -> Frame:
    """The frame for one district over the given years, from the ERA5 stage features."""
    from tools.era5.district_suitability import collect_vectors
    vectors = collect_vectors(district, years, config, available_years)
    return Frame([v["row"] for v in vectors], config=config, catalog=catalog, district=district)
