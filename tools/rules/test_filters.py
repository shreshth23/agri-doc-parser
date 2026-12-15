"""Run: python -m unittest tools.rules.test_filters -v

The dry-spell, heat-and-drought, transplant-shock and cold-nights filters on
synthetic data, and the establishment and flowering-nights dataset builders. (The heat filter is in test_evidence.py.)
"""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from tools.era5 import build_establishment as B
from tools.era5 import build_flowering_nights as BN
from tools.rules import engine as E
from tools.rules.catalog import get_catalog
from tools.rules.test_signals import SHORT, base_rows, parked_catalog, temp_catalog, write_csv

HEAT = "agronomic_attributes.tolerance_heat"
DROUGHT = "agronomic_attributes.tolerance_drought"
STEM = "dus_grouping.stem_length_excluding_panicles"
FROST = "agronomic_attributes.tolerance_frost"
YEARS, OFFSETS = (2023, 2024), (0, 1, 2)


def catalog_with(tmp: Path, anthesis: dict | None = None, establishment: dict | None = None, nights: dict | None = None):
    """The shipped rice catalogue reading synthetic flowering-hours, establishment and
    flowering-night files. `anthesis` is {code: temperature}; `establishment` is
    {code: (tmax, rh)}; `nights` is {code: (coldest night, mean of weekly minima)}."""
    extra = {}
    for name, values, columns in (("anthesis", anthesis, ["s5_anthesis_tmax_C"]), ("establishment", establishment, ["s1_temp_max_C", "s1_rh_pct"]),
                                  ("flowering_nights", nights, ["s5_tmin_C", "s5_tmin_mean_C"])):
        if values is None:
            continue
        for year in YEARS:
            for offset in OFFSETS:
                write_csv(tmp / f"{name}_{year}_short_rice_on{offset}.csv", ["ADM2_CODE"] + columns,
                          [[code] + (list(v) if isinstance(v, tuple) else [v]) for code, v in values.items()])
        extra[f"sources/era5_{name}.json"] = {
            "id": f"era5_{name}", "loader": "csv_vector", "kind": f"{name} data",
            "path": (tmp / (name + "_{year}_{duration}_{crop}_on{offset}.csv")).as_posix(),
            "provides": {c: {} for c in columns}}
    return temp_catalog(tmp, extra)


def run(cat, rule, traits, code="101", **row):
    return E.evaluate_rule(cat.rules[rule], crop="rice", traits=traits, vectors=base_rows(code, **row), catalog=cat, config=SHORT)


def active(result):
    return {s["signal_id"]: s["active"] for s in result["evidence"]["signals"]}


class ShippedFiltersTests(unittest.TestCase):
    def test_shipped_filters_flag_and_weather_ones_have_a_card(self):
        cat = get_catalog("rice")
        self.assertEqual(sorted(cat.rules), ["dry_before_flowering", "heat_and_drought_together", "heat_at_anthesis", "land_water_depth", "rain_until_harvest", "transplant_shock", "water_fit"])
        for rule in cat.rules.values():
            if rule.get("uses"):   # a rule reading weather data has a card; a pure answer-vs-trait check has none
                self.assertIn(rule["card"], cat.cards)
            self.assertEqual(rule["decision"]["effect"]["type"], "flag")
            self.assertTrue(rule["enabled"])


class DryBeforeFloweringTests(unittest.TestCase):
    RULE = "dry_before_flowering"
    DRY = dict(s3_rainfall_mm=100.0, s4_rainfall_mm=50.0, s3_soil_moisture=0.2, s4_soil_moisture=0.2)     # short: below 210 mm, below 0.327
    WET = dict(s3_rainfall_mm=300.0, s4_rainfall_mm=200.0, s3_soil_moisture=0.45, s4_soil_moisture=0.45)

    @classmethod
    def setUpClass(cls):
        cls.cat = get_catalog("rice")

    def test_flags_a_drought_sensitive_variety_in_a_dry_district(self):
        r = run(self.cat, self.RULE, {DROUGHT: "sensitive"}, **self.DRY)
        self.assertEqual(r["status"], "flagged")
        self.assertIn("100%", r["reason"])
        self.assertEqual(run(self.cat, self.RULE, {DROUGHT: "moderate"}, **self.DRY)["status"], "flagged")

    def test_either_rain_or_soil_moisture_is_enough(self):
        rain_only = dict(self.WET, s3_rainfall_mm=100.0, s4_rainfall_mm=50.0)
        soil_only = dict(self.WET, s3_soil_moisture=0.2, s4_soil_moisture=0.2)
        r = run(self.cat, self.RULE, {DROUGHT: "sensitive"}, **rain_only)
        self.assertEqual((r["status"], active(r)["sig_01"], active(r)["sig_02"]), ("flagged", True, False))
        r = run(self.cat, self.RULE, {DROUGHT: "sensitive"}, **soil_only)
        self.assertEqual((r["status"], active(r)["sig_01"], active(r)["sig_02"]), ("flagged", False, True))

    def test_passes_a_wet_district_and_a_tolerant_variety(self):
        self.assertEqual(run(self.cat, self.RULE, {DROUGHT: "sensitive"}, **self.WET)["status"], "passed")
        self.assertEqual(run(self.cat, self.RULE, {DROUGHT: "tolerant"}, **self.DRY)["status"], "passed")

    def test_stem_length_is_context_not_a_requirement(self):
        short_stem = run(self.cat, self.RULE, {DROUGHT: "sensitive", STEM: "short"}, **self.DRY)
        tall = run(self.cat, self.RULE, {DROUGHT: "sensitive", STEM: "Very Long"}, **self.DRY)
        unknown = run(self.cat, self.RULE, {DROUGHT: "sensitive"}, **self.DRY)
        self.assertEqual([x["status"] for x in (short_stem, tall, unknown)], ["flagged"] * 3)
        self.assertEqual([active(x)["sig_03"] for x in (short_stem, tall, unknown)], [False, True, None])

    def test_no_drought_class_is_not_applicable_and_says_what_to_ask(self):
        r = run(self.cat, self.RULE, {STEM: "long"}, **self.DRY)
        self.assertEqual((r["status"], r["missing"]), ("not_applicable", ["drought_class"]))
        self.assertEqual(r["evidence"]["questions"][0]["missing_variable"], "drought_class")

    def test_missing_climate_is_not_applicable(self):
        r = run(self.cat, self.RULE, {DROUGHT: "sensitive"})
        self.assertEqual(r["status"], "not_applicable")


class HeatAndDroughtTests(unittest.TestCase):
    RULE = "heat_and_drought_together"

    def test_flags_only_when_hot_and_dry_in_the_same_season(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), anthesis={"101": 37.0, "102": 30.0})
            sensitive = {HEAT: "sensitive"}
            self.assertEqual(run(cat, self.RULE, sensitive, "101", s5_soil_moisture=0.2)["status"], "flagged")    # hot and dry
            self.assertEqual(run(cat, self.RULE, sensitive, "101", s5_soil_moisture=0.5)["status"], "passed")     # hot, wet
            self.assertEqual(run(cat, self.RULE, sensitive, "102", s5_soil_moisture=0.2)["status"], "passed")     # cool, dry

    def test_limit_follows_the_heat_class(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), anthesis={"101": 37.0})
            statuses = [run(cat, self.RULE, {HEAT: c}, s5_soil_moisture=0.2)["status"] for c in ("sensitive", "moderate", "tolerant")]
            self.assertEqual(statuses, ["flagged", "flagged", "passed"])

    def test_needs_only_the_heat_class(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), anthesis={"101": 37.0})
            r = run(cat, self.RULE, {DROUGHT: "sensitive"}, s5_soil_moisture=0.2)
            self.assertEqual((r["status"], r["missing"]), ("not_applicable", ["heat_class"]))
            no_drought = run(cat, self.RULE, {HEAT: "sensitive"}, s5_soil_moisture=0.2)
            both = run(cat, self.RULE, {HEAT: "sensitive", DROUGHT: "sensitive"}, s5_soil_moisture=0.2)
            self.assertEqual((no_drought["status"], active(no_drought)["sig_03"]), ("flagged", None))
            self.assertEqual((both["status"], active(both)["sig_03"]), ("flagged", True))

    def test_daily_maximum_form_is_context_only(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), anthesis={"101": 30.0})
            r = run(cat, self.RULE, {HEAT: "sensitive"}, s5_soil_moisture=0.2, s5_temp_max_C=40.0)   # afternoon hot and dry, flowering hours cool
            self.assertEqual((r["status"], active(r)["sig_01"], active(r)["sig_02"]), ("passed", False, True))

    def test_no_flowering_hours_data_is_not_applicable(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), anthesis={"101": 37.0})
            self.assertEqual(run(cat, self.RULE, {HEAT: "sensitive"}, "999", s5_soil_moisture=0.2, s5_temp_max_C=45.0)["status"], "not_applicable")


class TransplantShockTests(unittest.TestCase):
    RULE = "transplant_shock"

    def test_needs_heat_and_dry_air_together_and_no_trait(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), establishment={"101": (40.0, 30.0), "102": (40.0, 80.0), "103": (30.0, 30.0)})
            hot_dry = run(cat, self.RULE, {}, "101")
            self.assertEqual(hot_dry["status"], "flagged")
            self.assertIn("transplanted", hot_dry["reason"])
            self.assertEqual(hot_dry["missing"], [])
            self.assertEqual(run(cat, self.RULE, {}, "102")["status"], "passed")   # hot, humid
            self.assertEqual(run(cat, self.RULE, {}, "103")["status"], "passed")   # cool, dry
            self.assertEqual(run(cat, self.RULE, {}, "999")["status"], "not_applicable")

    def test_flag_keeps_the_score_and_the_card_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), establishment={"101": (40.0, 30.0)})
            r = run(cat, self.RULE, {}, "101")
            self.assertEqual(E.summarize_row([r]), {"excluded": False, "flagged": 1, "score_factor": 1.0})
            plain = dict(cat.rules[self.RULE])
            plain.pop("card")
            without = E.evaluate_rule(plain, crop="rice", traits={}, vectors=base_rows("101"), catalog=cat, config=SHORT)
            r.pop("evidence")
            self.assertEqual(r, without)


class ColdNightsTests(unittest.TestCase):
    RULE = "cold_nights_at_flowering"

    def test_flags_a_cold_sensitive_variety_on_cold_nights(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), nights={"101": (17.0, 19.0), "102": (24.0, 25.0)})
            r = run(cat, self.RULE, {FROST: "sensitive"}, "101")
            self.assertEqual(r["status"], "flagged")
            self.assertIn("17.0C", r["reason"])
            self.assertEqual(run(cat, self.RULE, {FROST: "moderate"}, "101")["status"], "flagged")
            self.assertEqual(run(cat, self.RULE, {FROST: "tolerant"}, "101")["status"], "passed")
            self.assertEqual(run(cat, self.RULE, {FROST: "sensitive"}, "102")["status"], "passed")

    def test_lasting_cold_is_context_only(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), nights={"101": (18.0, 23.0), "102": (21.0, 19.5)})
            one_cold_week = run(cat, self.RULE, {FROST: "sensitive"}, "101")
            self.assertEqual((one_cold_week["status"], active(one_cold_week)["sig_01"], active(one_cold_week)["sig_02"]), ("flagged", True, False))
            impossible = run(cat, self.RULE, {FROST: "sensitive"}, "102")     # mean below 20 but no night below 20: context alone
            self.assertEqual((impossible["status"], active(impossible)["sig_02"]), ("passed", True))

    def test_missing_trait_or_data_is_not_applicable(self):
        with tempfile.TemporaryDirectory() as d:
            cat = catalog_with(Path(d), nights={"101": (17.0, 19.0)})
            r = run(cat, self.RULE, {"agronomic_attributes.tolerance_temperature": "sensitive"}, "101")   # not used as a fallback
            self.assertEqual((r["status"], r["missing"]), ("not_applicable", ["cold_class"]))
            self.assertEqual(r["evidence"]["questions"][0]["missing_variable"], "cold_class")
            self.assertEqual(run(cat, self.RULE, {FROST: "sensitive"}, "999")["status"], "not_applicable")


class BuildFloweringNightsTests(unittest.TestCase):
    def test_uses_only_the_flowering_weeks(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            weekly, stage, out, crops = tmp / "weekly", tmp / "stage", tmp / "out", tmp / "crops"
            for folder in (weekly, stage, crops):
                folder.mkdir()
            (crops / "rice_short_kharif.json").write_text(json.dumps({
                "crop": "rice", "duration_class": "Short", "stages": [{"slug": "s5", "day_start": 63, "day_end": 75}]}), encoding="utf-8")
            # Onset week 20: flowering covers weeks 29 (63 // 7), 30 and 31 (75 // 7 = 10).
            write_csv(weekly / "ERA5_weekly_2024.csv", ["ADM2_CODE", "week_num", "weekly_temp_min_C"], [
                ["7", 28, 5],                              # before the stage
                ["7", 29, 21], ["7", 30, 18], ["7", 31, ""],   # a blank week is skipped
                ["7", 32, 5],                              # after the stage
            ])
            for offset in BN.OFFSETS:
                write_csv(stage / f"era5_stage_features_2024_short_rice_on{offset}.csv",
                          ["ADM2_CODE", "monsoon_onset_week"], [["7", 20], ["8", 20], ["9", ""]])
            manifest = BN.build([2024], weekly_dir=weekly, stage_dir=stage, out_dir=out, crops_dir=crops)
            with open(out / "flowering_nights_2024_short_rice_on0.csv", encoding="utf-8") as f:
                rows = {r["ADM2_CODE"]: (r["s5_tmin_C"], r["s5_tmin_mean_C"]) for r in csv.DictReader(f)}
            self.assertEqual(rows, {"7": ("18.0", "19.5"), "8": ("", ""), "9": ("", "")})
            self.assertEqual(manifest["rows_with_value"]["2024"], {"with_value": 3, "total": 9})


class BuildEstablishmentTests(unittest.TestCase):
    def test_uses_only_the_stage_weeks(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            weekly, stage, out, crops = tmp / "weekly", tmp / "stage", tmp / "out", tmp / "crops"
            for folder in (weekly, stage, crops):
                folder.mkdir()
            (crops / "rice_short_kharif.json").write_text(json.dumps({
                "crop": "rice", "duration_class": "Short", "stages": [{"slug": "s1", "day_start": 0, "day_end": 15}]}), encoding="utf-8")
            # Onset week 20: the stage covers weeks 20, 21 and 22 (days 0-15).
            write_csv(weekly / "ERA5_weekly_2024.csv", ["ADM2_CODE", "week_num", "weekly_temp_max_C", "weekly_rh_pct"], [
                ["7", 19, 50, 10],      # before the stage
                ["7", 20, 36, 40], ["7", 21, 39, 50], ["7", 22, 37, ""],   # a blank humidity is skipped
                ["7", 23, 50, 10],      # after the stage
            ])
            for offset in B.OFFSETS:
                write_csv(stage / f"era5_stage_features_2024_short_rice_on{offset}.csv",
                          ["ADM2_CODE", "monsoon_onset_week"], [["7", 20], ["8", 20], ["9", ""]])
            manifest = B.build([2024], weekly_dir=weekly, stage_dir=stage, out_dir=out, crops_dir=crops)
            with open(out / "establishment_2024_short_rice_on0.csv", encoding="utf-8") as f:
                rows = {r["ADM2_CODE"]: (r["s1_temp_max_C"], r["s1_rh_pct"]) for r in csv.DictReader(f)}
            self.assertEqual(rows, {"7": ("39.0", "45.0"), "8": ("", ""), "9": ("", "")})
            self.assertEqual(manifest["rows_with_value"]["2024"], {"with_value": 3, "total": 9})


class RainUntilHarvestTests(unittest.TestCase):
    """rain_until_harvest: a rainfed field, and grain filling short of rain in >= 40% of seasons."""

    @classmethod
    def setUpClass(cls):
        cls.cat = get_catalog("rice")

    def check(self, farm, wb, rain=20.0):
        return E.evaluate_rule(self.cat.rules["rain_until_harvest"], crop="rice", traits={},
                               vectors=base_rows("101", s6_water_balance_mm=wb, s6_rainfall_mm=rain),
                               catalog=self.cat, config=SHORT, farm=farm)

    def test_rainfed_field_with_dry_grain_filling_is_flagged(self):
        r = self.check({"water_regime": "rainfed"}, -40.0)
        self.assertEqual(r["status"], "flagged")
        self.assertIn("100%", r["reason"])
        self.assertEqual(self.check({"water_regime": "rainfed"}, 25.0)["status"], "passed")

    def test_irrigated_or_unanswered(self):
        r = self.check({"water_regime": "irrigated"}, -40.0)
        self.assertEqual((r["status"], r["farm_skip"]), ("not_applicable", {"water_regime": "irrigated"}))
        r = self.check({}, -40.0)
        self.assertEqual((r["status"], r["missing"]), ("not_applicable", ["water_regime"]))

    def test_needs_no_variety_trait(self):
        self.assertEqual(self.cat.rules["rain_until_harvest"].get("variety", []), [])


class LandWaterDepthTests(unittest.TestCase):
    """land_water_depth: plant height (DUS stem length) against how deep water stands."""

    @classmethod
    def setUpClass(cls):
        cls.cat = get_catalog("rice")

    def check(self, stem, land):
        traits = {STEM: stem} if stem else {}
        return E.evaluate_rule(self.cat.rules["land_water_depth"], crop="rice", traits=traits, vectors=[],
                               catalog=self.cat, config=SHORT, farm={"land_type": land})

    def test_short_plants_flagged_where_water_stands_deep(self):
        self.assertEqual(self.check("Short", "lowland")["status"], "flagged")
        self.assertEqual(self.check("Medium", "lowland")["status"], "passed")
        self.assertEqual(self.check("Medium", "deepwater")["status"], "flagged")
        self.assertEqual(self.check("Long", "deepwater")["status"], "passed")
        self.assertIn("very short", self.check("Very short", "lowland")["reason"])

    def test_shallow_land_is_not_concerned(self):
        for land in ("upland", "medium"):
            r = self.check("Very short", land)
            self.assertEqual((r["status"], r["farm_skip"]), ("not_applicable", {"land_type": land}))

    def test_unknown_height_is_not_checked(self):
        r = self.check(None, "lowland")
        self.assertEqual((r["status"], r["missing"]), ("not_applicable", ["stem_class"]))


class FarmAnswerFilterTests(unittest.TestCase):
    """water_fit and fertility_fit: a farmer's answer against a registered trait."""

    @classmethod
    def setUpClass(cls):
        cls.cat = parked_catalog()   # shipped rules plus fertility_fit, which is parked but kept tested

    def check(self, rule, traits, farm):
        return E.evaluate_rule(self.cat.rules[rule], crop="rice", traits=traits, vectors=[],
                               catalog=self.cat, config=SHORT, farm=farm)

    def test_irrigated_variety_on_rainfed_field_is_flagged(self):
        r = self.check("water_fit", {"irrigation": "Irrigated"}, {"water_regime": "rainfed"})
        self.assertEqual(r["status"], "flagged")
        self.assertEqual(r["inputs"]["water_regime"], {"value": "rainfed", "from": "farmer"})

    def test_rainfed_or_both_variety_passes(self):
        for reg in ("Rainfed", "Both"):
            self.assertEqual(self.check("water_fit", {"irrigation": reg}, {"water_regime": "rainfed"})["status"], "passed")
        self.assertEqual(self.check("water_fit", {"irrigation": "Irrigated"}, {"water_regime": "irrigated"})["status"], "passed")

    def test_unanswered_or_unknown_answer_is_not_applicable(self):
        for farm in ({}, {"water_regime": "flooded"}):
            r = self.check("water_fit", {"irrigation": "Irrigated"}, farm)
            self.assertEqual(r["status"], "not_applicable")
            self.assertEqual(r["missing"], ["water_regime"])
            self.assertIn("farmer has not answered", r["reason"])
        r = self.check("water_fit", {}, {"water_regime": "rainfed"})
        self.assertEqual(r["missing"], ["irrigation_class"])

    def test_fertility_range_keeps_its_lower_end(self):
        flagged = self.check("fertility_fit", {"soil_fertility": "Medium to High"}, {"soil_fertility_class": "low"})
        self.assertEqual(flagged["status"], "flagged")
        self.assertIn("medium-fertility", flagged["reason"])
        self.assertEqual(self.check("fertility_fit", {"soil_fertility": "Medium to High"}, {"soil_fertility_class": "medium"})["status"], "passed")
        self.assertEqual(self.check("fertility_fit", {"soil_fertility": "Low"}, {"soil_fertility_class": "low"})["status"], "passed")
        self.assertEqual(self.check("fertility_fit", {"soil_fertility": "sandy"}, {"soil_fertility_class": "low"})["missing"], ["fertility_need"])

    def test_metadata_lists_farm_inputs(self):
        self.assertEqual(E.rule_metadata(self.cat.rules["land_water_depth"], self.cat)["farm_inputs"], ["land_type"])
        self.assertEqual(E.rule_metadata(self.cat.rules["heat_at_anthesis"], self.cat)["farm_inputs"], [])

    def test_unknown_farm_variable_fails_at_load(self):
        rule = json.loads((E.RULES_DIR / "crops/rice/definitions/water_fit.json").read_text(encoding="utf-8"))
        rule["farm"] = ["heat_class"]
        rule["requires"] = ["irrigation_class", "heat_class"]
        rule["decision"]["when"] = {"eq": [{"var": "heat_class"}, "rainfed"]}
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(E.RuleError, "not farmer answers"):
            temp_catalog(Path(tmp), {"definitions/water_fit.json": rule})

    def test_attribute_map_must_give_allowed_values(self):
        bad = {"id": "x", "sources": ["a"], "allowed": ["low"], "map": {"poor": "very low"}}
        with self.assertRaisesRegex(E.RuleError, "not in 'allowed'"):
            E.validate_attribute(bad)


if __name__ == "__main__":
    unittest.main()
