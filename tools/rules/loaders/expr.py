"""Derived variables: a column computed from other columns, declared in JSON.

    "provides": {
      "pre_flowering_rainfall_mm": {
        "unit": "mm",
        "expr": { "add": [ {"var": "s3_rainfall_mm"}, {"var": "s4_rainfall_mm"} ] }
      }
    }

Computed once per row, so several signals can share it. Unknown inputs give an
unknown result (the interpreter's usual rule) — never a default.
"""

from __future__ import annotations

from typing import Any

from ..engine import RuleError, _validate_expr, evaluate, expr_vars
from . import Source


class ExprSource(Source):
    @classmethod
    def validate(cls, raw: dict, where: str) -> None:
        if not raw.get("provides"):
            raise RuleError(f"{where}: loader 'expr' needs a non-empty 'provides'")
        for name, spec in raw["provides"].items():
            if not isinstance(spec, dict) or "expr" not in spec:
                raise RuleError(f"{where}: provides.{name} needs 'expr'")
            _validate_expr(spec["expr"], f"{where} provides.{name}.expr")
            if name in expr_vars(spec["expr"]):
                raise RuleError(f"{where}: provides.{name} is defined in terms of itself")

    def depends_on(self, variable: str) -> set[str]:
        return expr_vars(self.decl["provides"][variable]["expr"])

    def value(self, variable: str, row: dict, config) -> Any:
        return evaluate(self.decl["provides"][variable]["expr"], row)
