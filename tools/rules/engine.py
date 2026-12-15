"""
Signal-based rule engine. Everything a rule needs is JSON, in four kinds of
folder, and this module is the only Python that interprets them:

    sources/      a dataset and the variables it provides (JSON + a named loader)
    attributes/   one trait of the variety: where to read it, allowed values
    signals/      one named, reusable measurement that returns one value
    definitions/  rules: bind signals (with arguments) and decide an effect

Rules and signals differ by crop, so those folders exist once under common/
(every crop) and once under crops/<crop>/ (that crop only); catalog.py merges
the two into one catalogue per crop.

See docs/RULES.md for the schemas and worked examples.

A rule combines VARIETY attributes (traits like heat tolerance, passed in by
the caller) with signals measured on a district's FRAME (one row per year x
onset-offset, see frame.py), and yields one status per (rule, district):

    passed | excluded | flagged | penalized | not_applicable

`not_applicable` is never silently "passed": a rule whose required variety
attribute is missing (most varieties lack heat-tolerance data), or whose
signals have no usable data, says so and says which input.

Expressions are JSON nodes, evaluated by a small interpreter — no eval().
Missing data propagates as None ("unknown") through comparisons/arithmetic,
so a row with a null value is skipped, not counted as passing. Nothing is
ever defaulted.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

RULES_DIR = Path(__file__).resolve().parent

EFFECT_TYPES = {"exclude", "flag", "penalize"}
AGG_OPS = {"share_true", "count_true", "count", "mean", "min", "max"}
STATUS_FOR_EFFECT = {"exclude": "excluded", "flag": "flagged", "penalize": "penalized"}
ATTRIBUTE_TYPES = {"category", "number"}
SIGNAL_SIDES = {"location", "variety"}
FRAME_SIDES = {"target", "source"}
_EMPTY_TRAIT_VALUES = {"", "none", "null", "nan", "n/a", "na"}
_ID_RE = re.compile(r"[a-z0-9_]+")

# op -> allowed arg count (None = variadic, >=1)
_ARITY: dict[str, Optional[int]] = {
    "gt": 2, "ge": 2, "lt": 2, "le": 2, "eq": 2, "ne": 2,
    "and": None, "or": None, "not": 1,
    "add": None, "mul": None, "sub": 2, "div": 2, "abs": 1,
    "in": 2, "lookup": 2, "if": 3, "coalesce": None,
    "at_least": 2,
}


_ALIASES = {"all": "and", "any": "or"}

# Rule keys from the inline (pre-signal) format, and where each one moved.
_MOVED_RULE_KEYS = {
    "inputs": "declare traits in attributes/*.json and list their ids under 'variety'",
    "per_vector": "move it to a signal in signals/*.json and bind it under 'uses'",
    "aggregate": "move it to a signal in signals/*.json and bind it under 'uses'",
    "min_vectors": "set it on the signal in signals/*.json",
}


class RuleError(ValueError):
    """A source, attribute, signal or rule definition is malformed (raised at
    load time, with file + path)."""


# ── Expression interpreter ───────────────────────────────────────────────────

def _is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _lookup_path(scope: dict, path: str) -> Any:
    cur: Any = scope
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def evaluate(node: Any, scope: dict) -> Any:
    """Evaluate an expression node against `scope`. None means unknown."""
    if node is None or isinstance(node, (bool, int, float, str)):
        return node
    if isinstance(node, list):
        return [evaluate(n, scope) for n in node]
    if not isinstance(node, dict) or len(node) != 1:
        raise RuleError(f"expression node must be a literal, list, or single-key operator: {node!r}")

    (op, args), = node.items()
    op = _ALIASES.get(op, op)
    if op == "var":
        return _lookup_path(scope, args)
    if op not in _ARITY:
        raise RuleError(f"unknown operator {op!r}")
    if not isinstance(args, list):
        raise RuleError(f"operator {op!r} takes a list of arguments, got {args!r}")

    if op == "if":
        cond = evaluate(args[0], scope)
        if cond is None:
            return None
        return evaluate(args[1] if cond else args[2], scope)
    if op == "coalesce":
        for a in args:
            v = evaluate(a, scope)
            if v is not None:
                return v
        return None

    vals = [evaluate(a, scope) for a in args]

    if op in ("gt", "ge", "lt", "le"):
        a, b = vals
        if a is None or b is None or not (_is_num(a) and _is_num(b)):
            return None
        return {"gt": a > b, "ge": a >= b, "lt": a < b, "le": a <= b}[op]
    if op in ("eq", "ne"):
        a, b = vals
        if a is None or b is None:
            return None
        if isinstance(a, str) and isinstance(b, str):
            a, b = a.lower(), b.lower()
        return (a == b) if op == "eq" else (a != b)
    if op == "and":
        if any(v is False for v in vals):
            return False
        return None if any(v is None for v in vals) else True
    if op == "or":
        if any(v is True for v in vals):
            return True
        return None if any(v is None for v in vals) else False
    if op == "not":
        return None if vals[0] is None else (not vals[0])
    if op in ("add", "mul"):
        if any(not _is_num(v) for v in vals):
            return None
        out = vals[0]
        for v in vals[1:]:
            out = out + v if op == "add" else out * v
        return out
    if op in ("sub", "div"):
        a, b = vals
        if not (_is_num(a) and _is_num(b)):
            return None
        if op == "div":
            return None if b == 0 else a / b
        return a - b
    if op == "abs":
        return abs(vals[0]) if _is_num(vals[0]) else None
    if op == "in":
        x, lst = vals
        if x is None or not isinstance(lst, list):
            return None
        if isinstance(x, str):
            return x.lower() in [s.lower() for s in lst if isinstance(s, str)]
        return x in lst
    if op == "lookup":
        table, key = vals
        if not isinstance(table, dict) or key is None:
            return None
        return table.get(key.lower() if isinstance(key, str) else key)
    if op == "at_least":
        # "n of these are true", three-valued: true once enough are true,
        # false once the unknowns can no longer make up the difference.
        n, items = vals
        if not _is_num(n) or not isinstance(items, list):
            return None
        true = sum(1 for v in items if v is True)
        unknown = sum(1 for v in items if v is None)
        if true >= n:
            return True
        return False if true + unknown < n else None
    raise RuleError(f"unhandled operator {op!r}")  # pragma: no cover


def _validate_expr(node: Any, where: str) -> None:
    if node is None or isinstance(node, (bool, int, float, str)):
        return
    if isinstance(node, list):
        for i, n in enumerate(node):
            _validate_expr(n, f"{where}[{i}]")
        return
    if not isinstance(node, dict) or len(node) != 1:
        raise RuleError(f"{where}: expression must be a literal, list, or single-key operator, got {node!r}")
    (op, args), = node.items()
    op = _ALIASES.get(op, op)
    if op == "var":
        if not isinstance(args, str) or not args:
            raise RuleError(f"{where}: 'var' takes a non-empty string name")
        return
    if op not in _ARITY:
        raise RuleError(f"{where}: unknown operator {op!r} (known: var, {', '.join(sorted(_ARITY))})")
    if not isinstance(args, list):
        raise RuleError(f"{where}: operator {op!r} takes a list of arguments")
    want = _ARITY[op]
    if want is not None and len(args) != want:
        raise RuleError(f"{where}: operator {op!r} takes {want} argument(s), got {len(args)}")
    if want is None and len(args) < 1:
        raise RuleError(f"{where}: operator {op!r} needs at least 1 argument")
    for i, a in enumerate(args):
        _validate_expr(a, f"{where}.{op}[{i}]")


def expr_vars(node: Any) -> set[str]:
    """Top-level names an expression reads through `var` ('params.x' -> 'params')."""
    if isinstance(node, list):
        return set().union(*(expr_vars(n) for n in node)) if node else set()
    if not isinstance(node, dict) or len(node) != 1:
        return set()
    (op, args), = node.items()
    if op == "var":
        return {args.split(".")[0]} if isinstance(args, str) and args else set()
    return expr_vars(args) if isinstance(args, list) else set()


def _check_id(raw: dict, source: str, what: str) -> None:
    if not isinstance(raw, dict):
        raise RuleError(f"{source}: {what} must be a JSON object")
    if "id" not in raw:
        raise RuleError(f"{source}: missing required key 'id'")
    if not _ID_RE.fullmatch(str(raw["id"])):
        raise RuleError(f"{source}: 'id' must be lowercase letters/digits/underscores")


# ── Variety attributes ───────────────────────────────────────────────────────

def validate_attribute(raw: dict, source: str = "<attribute>") -> None:
    _check_id(raw, source, "attribute")
    if not isinstance(raw.get("sources"), list) or not raw["sources"]:
        raise RuleError(f"{source}: 'sources' must be a non-empty list of variety-record paths")
    kind = raw.get("type", "category")
    if kind not in ATTRIBUTE_TYPES:
        raise RuleError(f"{source}: 'type' must be one of {sorted(ATTRIBUTE_TYPES)}")
    if "allowed" in raw and not isinstance(raw["allowed"], list):
        raise RuleError(f"{source}: 'allowed' must be a list")
    if "map" in raw:
        # raw record value (any case) -> one allowed value, e.g. "Medium to High" -> "medium"
        if not isinstance(raw["map"], dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in raw["map"].items()):
            raise RuleError(f"{source}: 'map' must be an object of record value -> allowed value")
        allowed = [str(a).lower() for a in raw.get("allowed", [])]
        bad = [v for v in raw["map"].values() if allowed and v.lower() not in allowed]
        if bad:
            raise RuleError(f"{source}: 'map' gives value(s) {bad} that are not in 'allowed'")
    for bound in ("min", "max"):
        if bound in raw and not _is_num(raw[bound]):
            raise RuleError(f"{source}: '{bound}' must be a number")


def _clean_trait(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip().lower()
    return None if s in _EMPTY_TRAIT_VALUES else s


def _attribute_value(spec: dict, raw: Any) -> Any:
    """One trait value, typed and checked against the attribute; None = not usable."""
    v = _clean_trait(raw)
    if v is None:
        return None
    if spec.get("type", "category") == "number":
        try:
            num = float(v)
        except ValueError:
            return None
        if ("min" in spec and num < spec["min"]) or ("max" in spec and num > spec["max"]):
            return None
        return num
    mapping = {str(k).strip().lower(): str(m).lower() for k, m in (spec.get("map") or {}).items()}
    v = mapping.get(v, v)
    allowed = spec.get("allowed")
    if allowed and v not in [str(a).lower() for a in allowed]:
        return None
    return v


def resolve_attributes(attributes: dict[str, dict], names: list[str], traits: dict) -> tuple[dict, dict]:
    """(values, provenance). First usable trait in `sources` wins; a value
    outside `allowed` (or outside a number's min/max) is treated as missing
    rather than guessed."""
    values: dict[str, Any] = {}
    provenance: dict[str, Any] = {}
    for name in names:
        values[name] = None
        provenance[name] = None
        spec = attributes.get(name)
        if spec is None:
            continue
        for source in spec["sources"]:
            v = _attribute_value(spec, traits.get(source))
            if v is None:
                continue
            values[name] = v
            provenance[name] = source
            break
    return values, provenance


# ── Signals ──────────────────────────────────────────────────────────────────

def validate_signal(raw: dict, source: str = "<signal>") -> None:
    def fail(msg: str):
        raise RuleError(f"{source}: {msg}")

    _check_id(raw, source, "signal")
    side = raw.get("side", "location")
    if side not in SIGNAL_SIDES:
        fail(f"'side' must be one of {sorted(SIGNAL_SIDES)}")
    args = raw.get("args", {})
    if not isinstance(args, dict):
        fail("'args' must be an object of argument name -> description")

    if side == "variety":
        if not isinstance(raw.get("attributes"), list) or not raw["attributes"]:
            fail("a variety signal needs a non-empty 'attributes' list")
        if "expr" not in raw:
            fail("a variety signal needs 'expr'")
        _validate_expr(raw["expr"], f"{source} expr")
        unknown = expr_vars(raw["expr"]) - set(raw["attributes"]) - set(args) - {"params"}
        if unknown:
            fail(f"expr uses unknown variable(s) {sorted(unknown)} — list them under 'attributes' or 'args'")
        return

    needs = raw.get("needs")
    if not isinstance(needs, list) or not needs:
        fail("'needs' must be a non-empty list of variable names")
    clash = set(needs) & set(args)
    if clash:
        fail(f"argument name(s) {sorted(clash)} clash with variables in 'needs'")
    known = set(needs) | set(args) | {"params"}
    for i, pv in enumerate(raw.get("per_vector", [])):
        if "name" not in pv or "expr" not in pv:
            fail(f"per_vector[{i}] needs 'name' and 'expr'")
        _validate_expr(pv["expr"], f"{source} per_vector[{i}].expr")
        unknown = expr_vars(pv["expr"]) - known
        if unknown:
            fail(f"per_vector[{i}] uses unknown variable(s) {sorted(unknown)} — list them under 'needs' or 'args'")
        known.add(pv["name"])
    agg = raw.get("aggregate")
    if not isinstance(agg, dict) or agg.get("op") not in AGG_OPS:
        fail(f"aggregate.op must be one of {sorted(AGG_OPS)}")
    if agg.get("of") not in known - set(args) - {"params"}:
        fail(f"aggregate.of {agg.get('of')!r} is not a per_vector name or a variable in 'needs'")


def _aggregate(op: str, values: list) -> Any:
    vals = [v for v in values if v is not None]
    if op == "count":
        return len(vals)
    if not vals:
        return None
    if op == "share_true":
        return sum(1 for v in vals if v) / len(vals)
    if op == "count_true":
        return sum(1 for v in vals if v)
    nums = [v for v in vals if _is_num(v)]
    if not nums:
        return None
    return {"mean": sum(nums) / len(nums), "min": min(nums), "max": max(nums)}[op]


def evaluate_signal(signal: dict, *, rows: Optional[list[dict]] = None, args: Optional[dict] = None,
                    attrs: Optional[dict] = None) -> dict:
    """One signal -> one value.

    Location signals read `rows` (frame rows: one dict per year x onset-offset);
    variety signals read `attrs`. status is 'ok' or 'unknown'; a row whose value
    is null is skipped, and fewer than `min_vectors` usable rows is 'unknown'."""
    args = dict(args or {})
    for name, spec in (signal.get("args") or {}).items():
        if args.get(name) is None and isinstance(spec, dict) and "default" in spec:
            args[name] = spec["default"]
    out = {"signal": signal["id"], "value": None, "status": "unknown", "used": 0, "total": 0, "reason": None}
    unknown_args = [name for name in (signal.get("args") or {}) if args.get(name) is None]
    if unknown_args:
        out["reason"] = "unknown argument(s): " + ", ".join(unknown_args)
        return out
    base = {"params": signal.get("params", {}), **args}

    if signal.get("side", "location") == "variety":
        out["value"] = evaluate(signal["expr"], {**(attrs or {}), **base})
        if out["value"] is None:
            out["reason"] = "a needed variety attribute is unknown"
        else:
            out["status"] = "ok"
        return out

    rows = rows or []
    per_vector = signal.get("per_vector", [])
    target = signal["aggregate"]["of"]
    column: list = []
    for row in rows:
        scope = {**row, **base}
        for pv in per_vector:
            scope[pv["name"]] = evaluate(pv["expr"], scope)
        column.append(scope.get(target))
    out["total"] = len(rows)
    out["used"] = sum(1 for v in column if v is not None)
    need = signal.get("min_vectors", 1)
    if out["used"] < need:
        out["reason"] = f"{out['used']} of {out['total']} rows usable (needs {need})"
        return out
    out["value"] = _aggregate(signal["aggregate"]["op"], column)
    if out["value"] is None:
        out["reason"] = "no usable values to aggregate"
    else:
        out["status"] = "ok"
    return out


# ── Evidence cards ───────────────────────────────────────────────────────────
# A card says why a rule exists: which measurements support it, how strongly,
# what could confound it, what to ask when data is missing, and the sources.
# It explains a decision and never changes one: only the rule's `when` decides.

CARD_SEVERITIES = {"low", "moderate", "high", "critical"}
CARD_DIRECTIONS = {"confirms", "suggests", "rules_out", "amplifies"}
CARD_CONFIDENCE = {"high", "medium", "low", "none"}
CARD_SENSITIVITY = {"global", "regional", "local"}


def validate_card(raw: dict, source: str = "<card>") -> None:
    """Structure of one evidence card. Whether its bindings match the rule that
    uses it is checked by catalog.load_catalog."""
    def fail(msg: str):
        raise RuleError(f"{source}: {msg}")

    _check_id(raw, source, "evidence card")
    for key in ("stress", "pathway", "overall_reasoning_note"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            fail(f"missing required text {key!r}")
    signals = raw.get("diagnostic_signals")
    if not isinstance(signals, list) or not signals:
        fail("'diagnostic_signals' must be a non-empty list")
    ids = [s.get("signal_id") for s in signals if isinstance(s, dict)]
    if len(ids) != len(signals) or None in ids or len(set(ids)) != len(ids):
        fail("every diagnostic signal needs its own 'signal_id'")
    for s in signals:
        where = f"signal {s['signal_id']}"
        for key in ("binding", "active_when", "explanation"):
            if key not in s:
                fail(f"{where} needs {key!r}")
        _validate_expr(s["active_when"], f"{source} {where}.active_when")
        for key, allowed in (("severity", CARD_SEVERITIES), ("direction", CARD_DIRECTIONS),
                             ("threshold_confidence", CARD_CONFIDENCE), ("context_sensitivity", CARD_SENSITIVITY)):
            if s.get(key) not in allowed:
                fail(f"{where}.{key} must be one of {sorted(allowed)}")
        unknown = set(s.get("interaction_with", [])) - set(ids)
        if unknown:
            fail(f"{where}.interaction_with names unknown signal(s) {sorted(unknown)}")
    confounders = raw.get("confounders")
    if not isinstance(confounders, list) or not confounders or \
            not all(isinstance(c, dict) and c.get("confounder") and c.get("how_to_distinguish") for c in confounders):
        fail("'confounders' must list at least one item with 'confounder' and 'how_to_distinguish'")
    for q in raw.get("missing_variable_questions", []):
        if not (isinstance(q, dict) and q.get("missing_variable") and q.get("question_to_user")
                and q.get("how_answer_updates_decision")):
            fail("each missing_variable_questions item needs 'missing_variable', 'question_to_user' "
                 "and 'how_answer_updates_decision'")
    sources = raw.get("sources")
    if not isinstance(sources, list) or not sources or \
            not all(isinstance(c, dict) and c.get("citation") and c.get("relevance_note") for c in sources):
        fail("'sources' must list at least one item with 'citation' and 'relevance_note'")


def _evidence_block(card: dict, scope: dict, missing: list) -> dict:
    """The card applied to one district: is each of its signals active? Unknown
    stays unknown. Reported beside the rule's status; never used to set it."""
    signals, summary = [], {d: 0 for d in sorted(CARD_DIRECTIONS)}
    summary["unknown"] = 0
    for s in card["diagnostic_signals"]:
        active = evaluate(s["active_when"], scope)
        active = None if active is None else bool(active)
        if active is None:
            summary["unknown"] += 1
        elif active:
            summary[s["direction"]] += 1
        value = scope.get(s["binding"])
        signals.append({"signal_id": s["signal_id"], "binding": s["binding"], "direction": s["direction"],
                        "severity": s["severity"], "threshold_confidence": s["threshold_confidence"],
                        "value": round(value, 4) if isinstance(value, float) else value, "active": active})
    return {"card": card["id"], "signals": signals, "summary": summary,
            "confounders": [c["confounder"] for c in card["confounders"]],
            "questions": [q for q in card.get("missing_variable_questions", []) if q["missing_variable"] in missing]}


# ── Rule loading / validation ────────────────────────────────────────────────

def validate_rule(raw: dict, source: str = "<rule>") -> None:
    """Structure of one rule file. Cross-references (does the signal exist, are
    its arguments bound, …) are checked by catalog.load_catalog."""
    def fail(msg: str):
        raise RuleError(f"{source}: {msg}")

    if not isinstance(raw, dict):
        fail("rule must be a JSON object")
    for key in ("id", "name", "decision"):
        if key not in raw:
            fail(f"missing required key {key!r}")
    if not _ID_RE.fullmatch(str(raw["id"])):
        fail("'id' must be lowercase letters/digits/underscores")
    for key, where in _MOVED_RULE_KEYS.items():
        if key in raw:
            fail(f"{key!r} is no longer part of a rule — {where} (see docs/RULES.md)")

    if "card" in raw and not isinstance(raw["card"], str):
        fail("'card' must be an evidence card id")
    variety = raw.get("variety", [])
    if not isinstance(variety, list) or not all(isinstance(v, str) for v in variety):
        fail("'variety' must be a list of attribute ids")
    farm = raw.get("farm", [])
    if not isinstance(farm, list) or not all(isinstance(v, str) and _ID_RE.fullmatch(v) for v in farm):
        fail("'farm' must be a list of farmer-answer variable ids")
    if set(farm) & set(variety):
        fail(f"{sorted(set(farm) & set(variety))} listed under both 'variety' and 'farm'")
    names: set[str] = set(variety) | set(farm)
    for i, d in enumerate(raw.get("derived", [])):
        if "name" not in d or "expr" not in d:
            fail(f"derived[{i}] needs 'name' and 'expr'")
        _validate_expr(d["expr"], f"{source} derived[{i}].expr")
        names.add(d["name"])

    for i, use in enumerate(raw.get("uses", [])):
        if not isinstance(use, dict) or not isinstance(use.get("signal"), str):
            fail(f"uses[{i}] needs 'signal' (a signal id)")
        alias = use.get("as", use["signal"])
        if not _ID_RE.fullmatch(str(alias)):
            fail(f"uses[{i}].as must be lowercase letters/digits/underscores")
        if alias in names:
            fail(f"uses[{i}].as {alias!r} is already used by another name in this rule")
        if use.get("on", "target") not in FRAME_SIDES:
            fail(f"uses[{i}].on must be one of {sorted(FRAME_SIDES)}")
        if not isinstance(use.get("with", {}), dict):
            fail(f"uses[{i}].with must be an object of argument name -> expression")
        for arg, expr in use.get("with", {}).items():
            _validate_expr(expr, f"{source} uses[{i}].with.{arg}")
        names.add(alias)

    dec = raw["decision"]
    if "when" not in dec or "effect" not in dec:
        fail("'decision' needs 'when' and 'effect'")
    _validate_expr(dec["when"], f"{source} decision.when")
    eff = dec["effect"]
    if eff.get("type") not in EFFECT_TYPES:
        fail(f"decision.effect.type must be one of {sorted(EFFECT_TYPES)}")
    if eff["type"] == "penalize" and not (_is_num(eff.get("factor")) and 0 < eff["factor"] <= 1):
        fail("a 'penalize' effect needs a numeric 'factor' in (0, 1]")
    for req in raw.get("requires", []):
        if req not in names:
            fail(f"'requires' names unknown variable {req!r}")


def load_definitions(directory: Path | str, validate, what: str = "definition",
                     files: Optional[dict] = None) -> dict[str, dict]:
    """{id: definition} for every *.json in the directory (validated). `files`,
    when given, is filled with {id: file name} for error messages."""
    out: dict[str, dict] = {}
    for path in sorted(Path(directory).glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuleError(f"{path.name}: invalid JSON ({exc})") from exc
        validate(raw, path.name)
        if raw["id"] in out:
            raise RuleError(f"{path.name}: duplicate {what} id {raw['id']!r}")
        out[raw["id"]] = raw
        if files is not None:
            files[raw["id"]] = path.name
    return out


def load_rules(directory: Path | str) -> dict[str, dict]:
    """{rule_id: rule} for the rule files in one folder, structure-checked only.
    For a crop's shipped rules, cross-checked against its signals, attributes
    and sources, use catalog.get_catalog(crop).rules."""
    rules = load_definitions(directory, validate_rule, "rule")
    for rule in rules.values():
        rule.setdefault("enabled", True)
    return rules


def rule_metadata(rule: dict, catalog) -> dict:
    """What /api/rules exposes — enough for a UI to render a toggle and the trait inputs.
    `scope` is "common" or the crop whose folder the rule lives in. A rule with
    an evidence card takes its evidence and caveats from the card."""
    card = catalog.cards.get(rule["card"]) if rule.get("card") else None
    evidence, caveats = rule.get("evidence", []), rule.get("caveats", [])
    if card:
        evidence = [f"{s['citation']}: {s['relevance_note']}" for s in card["sources"]] + evidence
        caveats = [f"{c['confounder']} {c['how_to_distinguish']}" for c in card["confounders"]] + caveats
    return {
        "id": rule["id"],
        "scope": catalog.scope_of("definitions", rule["id"]),
        "name": rule["name"],
        "short_name": rule.get("short_name"),   # plain-language title for the portal
        "plain": rule.get("plain"),             # one plain sentence for non-specialists
        "short_name_hi": rule.get("short_name_hi"),
        "plain_hi": rule.get("plain_hi"),
        "farm_context": rule.get("farm_context"),
        "farm_inputs": rule.get("farm", []),
        "description": rule.get("description"),
        "enabled": rule.get("enabled", True),
        "confidence": rule.get("confidence"),
        "effect": rule["decision"]["effect"]["type"],
        "applies_to": rule.get("applies_to", {}),
        "variety_inputs": {
            name: {"sources": catalog.attributes[name]["sources"], "allowed": catalog.attributes[name].get("allowed"),
                   "label": catalog.attributes[name].get("label"), "question": catalog.attributes[name].get("question"),
                   "label_hi": catalog.attributes[name].get("label_hi")}
            for name in rule.get("variety", []) if name in catalog.attributes
        },
        "signals": [
            {"signal": use["signal"], "as": use.get("as", use["signal"]), "on": use.get("on", "target")}
            for use in rule.get("uses", [])
        ],
        "requires": rule.get("requires", []),
        "evidence": evidence,
        "caveats": caveats,
        "card": card,
    }


# ── Evaluation ────────────────────────────────────────────────────────────────

_TEMPLATE_RE = re.compile(r"\{(\w+)(?::([^}]*))?\}")


def _render(template: str, scope: dict) -> str:
    def repl(m: re.Match) -> str:
        val = scope.get(m.group(1))
        if val is None:
            return "n/a"
        try:
            return format(val, m.group(2) or "")
        except (ValueError, TypeError):
            return str(val)
    return _TEMPLATE_RE.sub(repl, template)


def _result(rule: dict, status: str, **extra) -> dict:
    return {"rule_id": rule["id"], "status": status, "reason": None, "values": {},
            "missing": [], "inputs": {}, "signals": [], **extra}


def _context(config) -> dict:
    """Crop-configuration facts a rule may read as `context.*`."""
    if config is None:
        return {}
    return {"crop": config.crop, "season": config.season,
            "duration_class": config.duration_class.lower(), "total_days": config.total_days}


def _signal_cache_key(use: dict, args: dict) -> str:
    return json.dumps([use["signal"], args], sort_keys=True, default=str)


def _bind_signal(use: dict, signal: dict, scope: dict, frames: dict, catalog) -> dict:
    """Evaluate one `uses` entry; the returned record is what the API reports."""
    args = {name: evaluate(expr, scope) for name, expr in use.get("with", {}).items()}
    side = use.get("on", "target")
    record = {"as": use.get("as", use["signal"]), "on": side, "optional": bool(use.get("optional"))}

    if signal.get("side", "location") == "variety":
        return {**record, "on": "variety", "sources": [], **evaluate_signal(signal, args=args, attrs=scope)}

    frame = frames.get(side)
    if frame is None:
        return {**record, "signal": signal["id"], "value": None, "status": "unknown", "used": 0, "total": 0,
                "sources": [], "reason": f"no {side} district data was supplied"}
    frame.ensure(signal["needs"])
    key = _signal_cache_key(use, args)
    if key not in frame.cache:
        frame.cache[key] = evaluate_signal(signal, rows=frame.rows, args=args)
    res = dict(frame.cache[key])
    # Which datasets this signal read, and (when it could not be measured) which fell short.
    res["sources"] = sorted({frame.source_ids[v] for v in signal["needs"] if v in frame.source_ids})
    if res["status"] != "ok":
        short = [v for v in signal["needs"] if frame.coverage(v)[0] < max(signal.get("min_vectors", 1), 1)]
        notes = [f"{v}: {frame.notes[v]}" for v in short if v in frame.notes]
        res["reason"] = "; ".join(notes) or res["reason"]
        res["lacking"] = sorted({catalog.kind_of(v, frame.config) for v in (short or signal["needs"])})
    return {**record, **res}


def farm_inputs(rule: dict, farm: Optional[dict], farmer_vars: Optional[dict]) -> dict:
    """The farmer answers a rule reads (its `farm` list), lower-cased. An
    answer outside the variable's allowed values (variables.json) counts as
    unanswered, never guessed."""
    out = {}
    for name in rule.get("farm", []):
        v = _clean_trait((farm or {}).get(name))
        allowed = [str(a).lower() for a in ((farmer_vars or {}).get(name) or [])]
        out[name] = v if v is not None and (not allowed or v in allowed) else None
    return out


def farm_skip(rule: dict, farm: Optional[dict]) -> Optional[dict]:
    """A rule's optional `farm_context.skip_when` against a farmer's answers
    ({variable id: value}, ids from variables.json). Returns the matching
    {variable: value} when the rule does not concern this field, else None.
    An unanswered question never skips a rule."""
    skip_when = ((rule.get("farm_context") or {}).get("skip_when")) or {}
    for var, values in skip_when.items():
        answer = (farm or {}).get(var)
        if answer is not None and str(answer).lower() in [str(v).lower() for v in values]:
            return {var: answer}
    return None


def evaluate_rule(rule: dict, *, crop: Optional[str], traits: dict, vectors, source_vectors=None,
                  catalog=None, config=None, farm: Optional[dict] = None) -> dict:
    """Evaluate one rule for one target district.

    `vectors` is the target district's frame — a frame.Frame, or a plain list of
    rows (dicts of column -> value, one per year x onset-offset) that is wrapped
    into one. `source_vectors` is the same for the source district; it is only
    needed by rules that bind a signal with `"on": "source"`. `farm` holds a
    farmer's answers about the field; a rule whose `farm_context.skip_when`
    matches them is not_applicable with `farm_skip` set, before anything is measured."""
    from .frame import as_frame
    if catalog is None:
        from .catalog import get_catalog
        catalog = get_catalog(crop)

    applies = (rule.get("applies_to") or {}).get("crop")
    if applies and crop and crop.lower() not in [c.lower() for c in applies]:
        return _result(rule, "not_applicable", reason=f"rule applies to {applies}, not {crop!r}")

    skipped = farm_skip(rule, farm)
    if skipped:
        ctx = rule["farm_context"]
        return _result(rule, "not_applicable", farm_skip=skipped,
                       reason=ctx.get("reason") or f"does not concern this field ({skipped})")

    attrs, provenance = resolve_attributes(catalog.attributes, rule.get("variety", []), traits)
    answers = farm_inputs(rule, farm, getattr(catalog, "farmer_vars", None))
    scope: dict[str, Any] = {"params": rule.get("params", {}), "context": _context(config), **attrs, **answers}
    card = catalog.cards.get(rule["card"]) if rule.get("card") else None

    def done(status: str, **extra) -> dict:
        if card:
            extra["evidence"] = _evidence_block(card, scope, extra.get("missing", []))
        return _result(rule, status, **extra)

    for d in rule.get("derived", []):
        scope[d["name"]] = evaluate(d["expr"], scope)

    aliases = {use.get("as", use["signal"]) for use in rule.get("uses", [])}
    inputs = {k: {"value": attrs[k], "from": provenance[k]} for k in attrs}
    inputs.update({k: {"value": v, "from": "farmer" if v is not None else None} for k, v in answers.items()})
    missing = [r for r in rule.get("requires", []) if r not in aliases and scope.get(r) is None]
    if missing:
        unanswered = [m for m in missing if m in answers]
        unknown = [m for m in missing if m not in answers]
        parts = ([f"missing variety input(s): {', '.join(unknown)}"] if unknown else []) + \
                ([f"farmer has not answered: {', '.join(unanswered)}"] if unanswered else [])
        return done("not_applicable", missing=missing, inputs=inputs, reason="; ".join(parts))

    frames = {"target": as_frame(vectors, config=config, catalog=catalog),
              "source": as_frame(source_vectors, config=config, catalog=catalog)}
    signals = []
    for use in rule.get("uses", []):
        record = _bind_signal(use, catalog.signals[use["signal"]], scope, frames, catalog)
        scope[record["as"]] = record["value"]   # decisions use the exact value; the report rounds it
        signals.append({**record, "value": round(record["value"], 4)
                        if isinstance(record["value"], float) else record["value"]})

    # A rule never reports "passed" on data it could not measure.
    unusable = [s for s in signals if s["status"] != "ok" and s["on"] != "variety" and not s["optional"]]
    if unusable:
        lacking = sorted({k for s in unusable for k in s.get("lacking", [])})
        what = "/".join(lacking) + " data" if lacking else "data"
        return done("not_applicable", inputs=inputs, signals=signals,
                    reason=f"no usable {what} for this district")
    missing = [r for r in rule.get("requires", []) if scope.get(r) is None]
    if missing:
        return done("not_applicable", missing=missing, inputs=inputs, signals=signals,
                    reason="missing input(s): " + ", ".join(missing))

    verdict = evaluate(rule["decision"]["when"], scope)
    shown = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in scope.items()
             if k not in ("params", "context") and not isinstance(v, (dict, list))}
    if verdict is None:
        return done("not_applicable", inputs=inputs, values=shown, signals=signals,
                    reason="could not evaluate (a needed value is unknown)")
    if not verdict:
        return done("passed", inputs=inputs, values=shown, signals=signals)

    eff = rule["decision"]["effect"]
    out = done(STATUS_FOR_EFFECT[eff["type"]], inputs=inputs, values=shown, signals=signals,
               reason=_render(eff.get("reason", rule["name"]), scope))
    if eff["type"] == "penalize":
        out["score_factor"] = eff["factor"]
    return out


def apply_rules(rules: list[dict], *, crop: Optional[str], traits: dict, vectors, source_vectors=None,
                catalog=None, config=None, farm: Optional[dict] = None) -> list[dict]:
    """Every rule for one target district, sharing one frame (so a dataset is
    joined once and a signal bound the same way twice is measured once)."""
    from .frame import as_frame
    if catalog is None:
        from .catalog import get_catalog
        catalog = get_catalog(crop)
    target = as_frame(vectors, config=config, catalog=catalog)
    source = as_frame(source_vectors, config=config, catalog=catalog)
    return [evaluate_rule(r, crop=crop, traits=traits, vectors=target, source_vectors=source,
                          catalog=catalog, config=config, farm=farm) for r in rules]


def summarize_row(results: list[dict]) -> dict:
    """Collapse one district's rule results into what a UI needs at a glance."""
    factor = 1.0
    for r in results:
        factor *= r.get("score_factor", 1.0)
    return {
        "excluded": any(r["status"] == "excluded" for r in results),
        "flagged": sum(1 for r in results if r["status"] == "flagged"),
        "score_factor": round(factor, 6),
    }
