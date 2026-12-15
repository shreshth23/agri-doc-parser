"""Run: python -m unittest tools.rules.test_engine -v"""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from tools.rules import engine as E
from tools.rules.catalog import get_catalog
from tools.rules.test_signals import parked_catalog


def hot_vectors(tmax, n=6):
    return [{"s5_temp_max_C": tmax, "s3_rainfall_mm": 200.0, "s4_rainfall_mm": 100.0,
             "duration_class": "short"} for _ in range(n)]


def rain_vectors(s3, s4, n=6, duration="short"):
    return [{"s5_temp_max_C": 30.0, "s3_rainfall_mm": s3, "s4_rainfall_mm": s4,
             "duration_class": duration} for _ in range(n)]


class ExpressionTests(unittest.TestCase):
    def ev(self, node, **scope):
        return E.evaluate(node, scope)

    def test_comparisons_and_null_propagation(self):
        self.assertTrue(self.ev({"gt": [{"var": "x"}, 3]}, x=4))
        self.assertFalse(self.ev({"ge": [{"var": "x"}, 5]}, x=4))
        self.assertIsNone(self.ev({"gt": [{"var": "x"}, 3]}, x=None))
        self.assertIsNone(self.ev({"gt": [{"var": "missing"}, 3]}))
        self.assertIsNone(self.ev({"gt": ["hot", 3]}))  # type mismatch is unknown, not an error

    def test_three_valued_logic(self):
        self.assertFalse(self.ev({"all": [False, None]}))
        self.assertIsNone(self.ev({"all": [True, None]}))
        self.assertTrue(self.ev({"any": [True, None]}))
        self.assertIsNone(self.ev({"any": [False, None]}))
        self.assertIsNone(self.ev({"not": [None]}))

    def test_arithmetic(self):
        self.assertEqual(self.ev({"add": [1, 2, {"var": "x"}]}, x=4), 7)
        self.assertIsNone(self.ev({"add": [1, {"var": "x"}]}, x=None))
        self.assertIsNone(self.ev({"div": [1, 0]}))
        self.assertEqual(self.ev({"abs": [{"sub": [1, 5]}]}), 4)

    def test_lookup_in_coalesce_if(self):
        t = {"params": {"m": {"sensitive": 33}}}
        self.assertEqual(E.evaluate({"lookup": [{"var": "params.m"}, "Sensitive"]}, t), 33)
        self.assertIsNone(E.evaluate({"lookup": [{"var": "params.m"}, "unknown"]}, t))
        self.assertTrue(self.ev({"in": ["Long", ["long", "very long"]]}))
        self.assertEqual(self.ev({"coalesce": [None, None, 7]}), 7)
        self.assertEqual(self.ev({"if": [True, 1, 2]}), 1)

    def test_at_least_is_three_valued(self):
        self.assertTrue(self.ev({"at_least": [2, [True, True, None]]}))       # enough are true already
        self.assertFalse(self.ev({"at_least": [2, [True, False, False]]}))    # cannot reach 2
        self.assertIsNone(self.ev({"at_least": [2, [True, None, False]]}))    # depends on the unknown
        self.assertFalse(self.ev({"at_least": [3, [True, None, False]]}))     # unknowns cannot make up the gap
        self.assertTrue(self.ev({"at_least": [1, [{"var": "a"}, {"var": "b"}]]}, a=None, b=True))
        self.assertIsNone(self.ev({"at_least": [{"var": "n"}, [True]]}, n=None))

    def test_expr_vars_lists_top_level_names(self):
        node = {"all": [{"gt": [{"var": "x"}, {"var": "params.cut"}]}, {"in": [{"var": "cls"}, ["a", "b"]]}]}
        self.assertEqual(E.expr_vars(node), {"x", "params", "cls"})

    def test_unknown_operator_rejected_at_runtime_and_validation(self):
        with self.assertRaises(E.RuleError):
            E.evaluate({"exec": ["x"]}, {})
        with self.assertRaises(E.RuleError):
            E._validate_expr({"gt": [1]}, "t")  # wrong arity


class ValidationTests(unittest.TestCase):
    def base(self):
        return {"id": "r1", "name": "R", "decision": {"when": True, "effect": {"type": "flag"}}}

    def test_minimal_valid(self):
        E.validate_rule(self.base(), "t")

    def test_errors_are_specific(self):
        cases = {
            "missing required key": lambda r: r.pop("decision"),
            "'id' must be": lambda r: r.update(id="Bad Id"),
            "effect.type": lambda r: r["decision"]["effect"].update(type="delete"),
            "factor": lambda r: r["decision"]["effect"].update(type="penalize"),
            "'per_vector' is no longer part of a rule": lambda r: r.update(per_vector=[{"name": "a", "expr": 1}]),
            "'inputs' is no longer part of a rule": lambda r: r.update(inputs={"variety": {"v": {}}}),
            "'variety' must be a list": lambda r: r.update(variety={"heat_class": {}}),
            "uses[0] needs 'signal'": lambda r: r.update(uses=[{"as": "x"}]),
            "already used by another name": lambda r: r.update(
                variety=["heat_class"], uses=[{"signal": "s", "as": "heat_class"}]),
            "uses[0].on must be": lambda r: r.update(uses=[{"signal": "s", "on": "neighbour"}]),
            "unknown variable": lambda r: r.update(requires=["ghost"]),
            "unknown operator": lambda r: r["decision"].update(when={"eval": ["1"]}),
        }
        for expected, mutate in cases.items():
            r = self.base()
            mutate(r)
            with self.assertRaises(E.RuleError, msg=expected) as cm:
                E.validate_rule(r, "t.json")
            self.assertIn(expected, str(cm.exception))
            self.assertIn("t.json", str(cm.exception))

    def test_load_rejects_bad_json_and_duplicates(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(E.RuleError):
                E.load_rules(d)
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.json", "b.json"):
                (Path(d) / name).write_text(json.dumps(self.base()), encoding="utf-8")
            with self.assertRaises(E.RuleError) as cm:
                E.load_rules(d)
            self.assertIn("duplicate", str(cm.exception))


class ParkedRuleTests(unittest.TestCase):
    """The three earlier rules, kept in tools/rules/parked/ and not loaded by the
    engine. Tested so they still work if they are brought back."""

    @classmethod
    def setUpClass(cls):
        cls.cat = parked_catalog()
        cls.rules = cls.cat.rules

    def run_rule(self, rid, traits, vectors, crop="rice"):
        return E.evaluate_rule(self.rules[rid], crop=crop, traits=traits, vectors=vectors, catalog=self.cat)

    def test_parked_rules_load_beside_the_shipped_ones(self):
        shipped = {"heat_at_anthesis", "dry_before_flowering", "heat_and_drought_together", "transplant_shock",
                   "water_fit", "rain_until_harvest", "land_water_depth"}
        self.assertEqual(set(get_catalog("rice").rules), shipped)
        self.assertEqual(set(self.rules), shipped | {"heat_at_flowering", "pre_flowering_dryness", "photoperiod_day_length_shift",
                                                    "cold_nights_at_flowering", "fertility_fit"})

    # ── Rule 01 ──
    def test_heat_excludes_sensitive_in_hot_district(self):
        r = self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "Sensitive"}, hot_vectors(37.0))
        self.assertEqual(r["status"], "excluded")
        self.assertIn("33C", r["reason"])
        self.assertIn("100%", r["reason"])
        self.assertEqual(r["inputs"]["heat_class"], {"value": "sensitive", "from": "agronomic_attributes.tolerance_heat"})

    def test_heat_tolerant_variety_passes_same_district(self):
        r = self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "tolerant"}, hot_vectors(37.0))
        self.assertEqual(r["status"], "passed")

    def test_heat_share_threshold_matters(self):
        vecs = hot_vectors(37.0, 2) + hot_vectors(30.0, 8)  # 20% overheat < 40% cutoff
        self.assertEqual(self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "sensitive"}, vecs)["status"], "passed")
        vecs = hot_vectors(37.0, 4) + hot_vectors(30.0, 6)  # 40% >= cutoff
        self.assertEqual(self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "sensitive"}, vecs)["status"], "excluded")

    def test_heat_falls_back_to_tolerance_temperature_and_says_so(self):
        r = self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_temperature": "sensitive"}, hot_vectors(37.0))
        self.assertEqual(r["status"], "excluded")
        self.assertEqual(r["inputs"]["heat_class"]["from"], "agronomic_attributes.tolerance_temperature")

    def test_heat_prefers_tolerance_heat_over_temperature(self):
        r = self.run_rule("heat_at_flowering",
                          {"agronomic_attributes.tolerance_heat": "tolerant", "agronomic_attributes.tolerance_temperature": "sensitive"}, hot_vectors(37.0))
        self.assertEqual(r["status"], "passed")
        self.assertEqual(r["inputs"]["heat_class"]["from"], "agronomic_attributes.tolerance_heat")

    def test_missing_or_bad_trait_is_not_applicable_never_passed(self):
        for traits in ({}, {"agronomic_attributes.tolerance_heat": None}, {"agronomic_attributes.tolerance_heat": "null"},
                       {"agronomic_attributes.tolerance_heat": "somewhat hardy"}):
            r = self.run_rule("heat_at_flowering", traits, hot_vectors(40.0))
            self.assertEqual(r["status"], "not_applicable", traits)
            self.assertEqual(r["missing"], ["heat_class"])

    def test_no_usable_climate_is_not_applicable(self):
        vecs = [{"s5_temp_max_C": None, "duration_class": "short"}] * 6
        r = self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "sensitive"}, vecs)
        self.assertEqual(r["status"], "not_applicable")
        self.assertIn("climate", r["reason"])
        self.assertEqual(self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "sensitive"}, [])["status"], "not_applicable")

    def test_null_vectors_are_skipped_not_counted_as_passing(self):
        # 3 hot + 3 null: 100% of the USABLE vectors overheat -> excluded (not 50%)
        vecs = hot_vectors(37.0, 3) + [{"s5_temp_max_C": None, "duration_class": "short"}] * 3
        self.assertEqual(self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "sensitive"}, vecs)["status"], "excluded")

    def test_crop_scoping(self):
        r = self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": "sensitive"}, hot_vectors(40.0), crop="wheat")
        self.assertEqual(r["status"], "not_applicable")

    def test_exclusion_is_monotonic_in_heat_class(self):
        """Every district excluded for a tolerant variety is excluded for a moderate one, and for a sensitive one."""
        for tmax in [28, 31, 33.5, 35, 36.5, 38, 39.5, 41]:
            out = {c: self.run_rule("heat_at_flowering", {"agronomic_attributes.tolerance_heat": c}, hot_vectors(tmax))["status"] == "excluded"
                   for c in ("tolerant", "moderate", "sensitive")}
            self.assertTrue(out["tolerant"] <= out["moderate"] <= out["sensitive"], (tmax, out))

    # ── Rule 02 ──
    def test_dryness_flags_tall_drought_sensitive_in_dry_place(self):
        r = self.run_rule("pre_flowering_dryness",
                          {"dus_grouping.stem_length_excluding_panicles": "Very Long", "agronomic_attributes.tolerance_drought": "sensitive"}, rain_vectors(80, 40))
        self.assertEqual(r["status"], "flagged")
        self.assertIn("very long", r["reason"])

    def test_dryness_passes_for_short_stem_or_wet_district_or_tolerant_variety(self):
        base = {"dus_grouping.stem_length_excluding_panicles": "long", "agronomic_attributes.tolerance_drought": "moderate"}
        self.assertEqual(self.run_rule("pre_flowering_dryness", base, rain_vectors(300, 200))["status"], "passed")
        self.assertEqual(self.run_rule("pre_flowering_dryness", {**base, "dus_grouping.stem_length_excluding_panicles": "short"},
                                       rain_vectors(80, 40))["status"], "passed")
        self.assertEqual(self.run_rule("pre_flowering_dryness", {**base, "agronomic_attributes.tolerance_drought": "tolerant"},
                                       rain_vectors(80, 40))["status"], "passed")

    def test_dryness_threshold_is_per_duration(self):
        traits = {"dus_grouping.stem_length_excluding_panicles": "long", "agronomic_attributes.tolerance_drought": "sensitive"}
        # 215 mm: above short's 210 cut-off, below medium's 225
        self.assertEqual(self.run_rule("pre_flowering_dryness", traits, rain_vectors(150, 65, duration="short"))["status"], "passed")
        self.assertEqual(self.run_rule("pre_flowering_dryness", traits, rain_vectors(150, 65, duration="medium"))["status"], "flagged")

    def test_dryness_needs_both_traits(self):
        r = self.run_rule("pre_flowering_dryness", {"dus_grouping.stem_length_excluding_panicles": "long"}, rain_vectors(80, 40))
        self.assertEqual(r["status"], "not_applicable")
        self.assertEqual(r["missing"], ["drought_class"])


class EffectTests(unittest.TestCase):
    def test_penalize_carries_factor_and_summary_combines(self):
        rule = {"id": "p", "name": "P", "decision": {"when": True, "effect": {"type": "penalize", "factor": 0.8, "reason": "x"}}}
        E.validate_rule(rule, "t")
        r1 = E.evaluate_rule(rule, crop=None, traits={}, vectors=[])
        self.assertEqual((r1["status"], r1["score_factor"]), ("penalized", 0.8))
        s = E.summarize_row([r1, r1, {"status": "flagged"}, {"status": "excluded"}])
        self.assertEqual((s["excluded"], s["flagged"], s["score_factor"]), (True, 1, 0.64))

    def test_summary_of_nothing_is_neutral(self):
        self.assertEqual(E.summarize_row([]), {"excluded": False, "flagged": 0, "score_factor": 1.0})

    def test_evaluation_does_not_mutate_the_rule(self):
        cat = parked_catalog()
        rules = cat.rules
        before = copy.deepcopy(rules)
        E.evaluate_rule(rules["heat_at_flowering"], crop="rice", traits={"agronomic_attributes.tolerance_heat": "sensitive"}, vectors=hot_vectors(40), catalog=cat)
        self.assertEqual(rules, before)


if __name__ == "__main__":
    unittest.main()
