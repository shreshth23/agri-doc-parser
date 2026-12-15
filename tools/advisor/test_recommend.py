"""Tests for the farmer-side recommender (tools/advisor).

Run:  python -m unittest discover -s tools/advisor -t .
Uses the real climate and soil data with a handful of made-up variety records.
"""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from tools.rules.engine import RuleError, farm_skip
from tools.rules.test_signals import temp_catalog

with contextlib.redirect_stdout(io.StringIO()):
    from tools.advisor.recommend import Advisor
    from tools.advisor.varieties import DistrictIndex, build_varieties


def rec(name, reg, districts, states, maturity="Late", year="2024", **ag):
    return {"denomination": name, "reg_no": reg, "crop_name": "Rice", "season": ["Kharif"], "maturity": maturity,
            "districts": districts, "states": states, "agronomic_attributes": ag, "year": year}


RECORDS = [
    rec("HOMEGROWN", "R1", ["Cuttack"], ["Odisha"]),
    rec("FARAWAY", "R2", ["Bathinda"], ["Punjab"]),
    rec("TWOHOMES", "R3", ["Bathinda", "Jajpur"], ["Punjab", "Odisha"]),
    rec("SENSITIVE", "R4", ["Puri"], ["Odisha"], tolerance_heat="sensitive", tolerance_drought="sensitive"),
    rec("NOWHERE", "R5", ["Atlantis"], ["Odisha"]),
    rec("NOHOME", "R6", [], ["Odisha"]),
    rec("NODURATION", "R7", ["Cuttack"], ["Odisha"], maturity=None),
    rec("OLDCOPY", "R1", ["Puri"], ["Odisha"], year="2020"),   # same reg no, older: dropped
    {**rec("SHORTPLANT", "R8", ["Puri"], ["Odisha"], maturity="Early"), "irrigation": "Irrigated",
     "dus_grouping": {"stem_length_excluding_panicles": "Short"}},
]

_advisor = None


def advisor() -> Advisor:
    global _advisor
    if _advisor is None:
        with contextlib.redirect_stdout(io.StringIO()):
            _advisor = Advisor(records=RECORDS)
    return _advisor


def run(district, farm=None):
    with contextlib.redirect_stdout(io.StringIO()):
        return advisor().recommend(district, farm or {})


def by_name(result):
    return {r["name"]: r for r in result["results"]}


class VarietyTests(unittest.TestCase):
    def test_counts_and_latest_record_wins(self):
        a = advisor()
        self.assertEqual(a.by_key["R1"].homes, ["Cuttack"])            # the 2024 record, not the 2020 copy
        c = a.counts
        self.assertEqual((c["records"], c["scorable"], c["no_duration"], c["no_home_district"], c["home_not_placed"]),
                         (8, 5, 1, 1, 1))

    def test_district_resolution(self):
        idx = advisor().index
        self.assertEqual(idx.resolve("Cuttack")[0], "Cuttack")
        self.assertEqual(idx.resolve("Khamam", ["Telangana"]), ("Khammam", "close spelling"))
        self.assertEqual(idx.resolve("Khamam")[0], None)                # a guess needs the record's state
        self.assertEqual(idx.resolve("Atlantis", ["Odisha"])[0], None)

    def test_unplaced_home_is_not_scored(self):
        names = by_name(run("Cuttack"))
        self.assertNotIn("NOWHERE", names)
        self.assertNotIn("NOHOME", names)
        self.assertNotIn("NODURATION", names)


class RecommendTests(unittest.TestCase):
    def test_variety_from_this_district_leads(self):
        res = run("Cuttack")
        self.assertEqual(res["results"][0]["name"], "HOMEGROWN")
        self.assertTrue(res["results"][0]["grown_here"])

    def test_best_home_district_is_used(self):
        names = by_name(run("Cuttack"))
        a = advisor()
        two = names["TWOHOMES"]
        self.assertEqual(two["home"], "Jajapur")
        self.assertEqual(two["match_pct"], a.match("long", "Jajapur", "Cuttack")["match_pct"])
        self.assertGreater(two["match_pct"], names["FARAWAY"]["match_pct"])

    def test_irrigated_field_skips_drought_checks(self):
        checks = {c["rule_id"]: c for c in by_name(run("Puri", {"water_regime": "irrigated"}))["SENSITIVE"]["checks"]}
        for rid in ("dry_before_flowering", "heat_and_drought_together"):
            self.assertEqual(checks[rid]["status"], "not_applicable")
            self.assertEqual(checks[rid]["farm_skip"], {"water_regime": "irrigated"})
        self.assertIsNone(checks["heat_at_anthesis"]["farm_skip"])
        rainfed = {c["rule_id"]: c for c in by_name(run("Puri", {"water_regime": "rainfed"}))["SENSITIVE"]["checks"]}
        self.assertIsNone(rainfed["dry_before_flowering"]["farm_skip"])

    def test_direct_seeding_skips_transplant_shock(self):
        checks = {c["rule_id"]: c for c in by_name(run("Cuttack", {"establishment_method": "direct_seeded"}))["HOMEGROWN"]["checks"]}
        self.assertEqual(checks["transplant_shock"]["farm_skip"], {"establishment_method": "direct_seeded"})
        checks = {c["rule_id"]: c for c in by_name(run("Cuttack"))["HOMEGROWN"]["checks"]}
        self.assertIn(checks["transplant_shock"]["status"], ("passed", "flagged"))

    def test_sowing_time_picks_onset_case(self):
        a = advisor()
        late = a.frame("long", "Cuttack", a.offsets({"sowing": "1_week_late"}))
        every = a.frame("long", "Cuttack", a.offsets({}))
        self.assertEqual({r["onset_offset"] for r in late.rows}, {1.0})
        self.assertEqual(len(every.rows), 3 * len(late.rows))

    def test_order_ignores_checks(self):
        rows = [r for r in run("Puri")["results"] if not r["grown_here"]]
        self.assertEqual([r["match_pct"] for r in rows], sorted((r["match_pct"] for r in rows), reverse=True))

    def test_field_answers_feed_the_farm_checks(self):
        checks = lambda farm: {c["rule_id"]: c["status"] for c in by_name(run("Puri", farm))["SHORTPLANT"]["checks"]}
        unanswered = checks({})
        for rid in ("water_fit", "land_water_depth", "rain_until_harvest"):
            self.assertEqual(unanswered[rid], "not_applicable")
        poor = checks({"water_regime": "rainfed", "land_type": "lowland"})
        self.assertEqual((poor["water_fit"], poor["land_water_depth"]), ("flagged", "flagged"))
        self.assertIn(poor["rain_until_harvest"], ("passed", "flagged"))   # runs for every variety once rainfed
        good = checks({"water_regime": "irrigated", "land_type": "upland"})
        self.assertEqual((good["water_fit"], good["land_water_depth"], good["rain_until_harvest"]),
                         ("passed", "not_applicable", "not_applicable"))

    def test_harvest_window_keeps_shorter_durations(self):
        with contextlib.redirect_stdout(io.StringIO()):
            short_medium = advisor().recommend("Puri", {}, "short,medium")["results"]
            everything = advisor().recommend("Puri", {}, "all")["results"]
        self.assertEqual({r["duration"] for r in short_medium}, {"short"})   # SHORTPLANT is the only short one
        self.assertEqual({r["duration"] for r in everything}, {"short", "long"})


class FarmContextTests(unittest.TestCase):
    def test_skip_only_on_a_matching_answer(self):
        rule = {"farm_context": {"skip_when": {"water_regime": ["irrigated"]}}}
        self.assertEqual(farm_skip(rule, {"water_regime": "irrigated"}), {"water_regime": "irrigated"})
        self.assertIsNone(farm_skip(rule, {"water_regime": "rainfed"}))
        self.assertIsNone(farm_skip(rule, {}))
        self.assertIsNone(farm_skip({}, {"water_regime": "irrigated"}))

    def _rule_with(self, skip_when):
        import json
        from tools.rules import engine as E
        rule = json.loads((E.RULES_DIR / "crops/rice/definitions/transplant_shock.json").read_text(encoding="utf-8"))
        rule["farm_context"] = {"skip_when": skip_when}
        return rule

    def test_catalogue_rejects_unknown_farm_variable(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(RuleError, "not a farmer answer"):
            temp_catalog(Path(tmp), {"definitions/transplant_shock.json": self._rule_with({"heat_class": ["tolerant"]})})

    def test_catalogue_rejects_value_outside_allowed(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(RuleError, "must list values"):
            temp_catalog(Path(tmp), {"definitions/transplant_shock.json": self._rule_with({"water_regime": ["flooded"]})})


if __name__ == "__main__":
    unittest.main()
