"""Run: python -m unittest tools.rules.test_signals -v

Sources, frames, variety attributes, signals and the catalogue cross-checks —
the layers under the rules (the rules themselves are in test_engine.py).
"""

import csv
import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tools.era5.crop_config import load_config
from tools.era5.config import STAGE_FEATURES_DIR
from tools.rules import engine as E
from tools.rules.catalog import available_crops, get_catalog, load_catalog
from tools.rules.frame import Frame, build_frame
from tools.rules.loaders.solar import solar_day

REPO = Path(__file__).resolve().parents[2]
SHORT = load_config(REPO / "tools" / "era5" / "crops" / "rice_short_kharif.json")
RICE = "crops/rice"
PARKED = Path(__file__).resolve().parent / "parked"


def temp_catalog(tmp: Path, extra: dict, crop: str = "rice"):
    """The shipped and parked common/ and crops/rice/ copied into `tmp`, plus
    `extra` {relative path: JSON content}. A path that does not start with
    common/ or crops/ goes under crops/rice/."""
    for scope in ("common", RICE):
        shutil.copytree(E.RULES_DIR / scope, tmp / scope, dirs_exist_ok=True)
    shutil.copytree(PARKED, tmp, dirs_exist_ok=True)
    for rel, content in extra.items():
        path = tmp / (rel if rel.startswith(("common/", "crops/")) else f"{RICE}/{rel}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content), encoding="utf-8")
    return load_catalog(tmp, crop=crop)


_parked_dir = None


def parked_catalog():
    """The shipped rice catalogue plus everything parked in tools/rules/parked/
    (not loaded by the engine; kept as tested examples of other rules, signals,
    sources and attributes)."""
    global _parked_dir
    if _parked_dir is None:
        _parked_dir = tempfile.TemporaryDirectory()
        tmp = Path(_parked_dir.name)
        for scope in ("common", RICE):
            shutil.copytree(E.RULES_DIR / scope, tmp / scope, dirs_exist_ok=True)
        shutil.copytree(PARKED, tmp, dirs_exist_ok=True)
    return load_catalog(_parked_dir.name, crop="rice")


def write_csv(path: Path, header: list, rows: list):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def base_rows(code="101", years=(2023, 2024), offsets=(0, 1, 2), week=24, **extra):
    return [{"ADM2_CODE": code, "ADM2_NAME": "Testpur", "year": float(y), "onset_offset": float(o),
             "monsoon_onset_week": float(week + o), "duration_class": "short", **extra}
            for y in years for o in offsets]


class AttributeTests(unittest.TestCase):
    ATTRS = {
        "heat_class": {"id": "heat_class", "sources": ["a.heat", "a.temp"], "allowed": ["tolerant", "sensitive"]},
        "flowering_h": {"id": "flowering_h", "type": "number", "sources": ["a.fot"], "min": 5, "max": 14},
    }

    def resolve(self, traits):
        return E.resolve_attributes(self.ATTRS, list(self.ATTRS), traits)

    def test_first_usable_source_wins_and_is_recorded(self):
        values, prov = self.resolve({"a.heat": "weird", "a.temp": "Sensitive"})
        self.assertEqual((values["heat_class"], prov["heat_class"]), ("sensitive", "a.temp"))

    def test_number_is_parsed_and_range_checked(self):
        self.assertEqual(self.resolve({"a.fot": "9.5"})[0]["flowering_h"], 9.5)
        for bad in ("early", "23", "", None):   # not a number, out of range, empty
            self.assertIsNone(self.resolve({"a.fot": bad})[0]["flowering_h"], bad)

    def test_validation(self):
        for expected, raw in {
            "'sources' must be": {"id": "x", "sources": []},
            "'type' must be": {"id": "x", "sources": ["p"], "type": "colour"},
            "'min' must be": {"id": "x", "sources": ["p"], "type": "number", "min": "low"},
            "'id' must be": {"id": "Bad Id", "sources": ["p"]},
        }.items():
            with self.assertRaises(E.RuleError) as cm:
                E.validate_attribute(raw, "a.json")
            self.assertIn(expected, str(cm.exception))


class SignalTests(unittest.TestCase):
    SHARE = {
        "id": "hot_share", "needs": ["t"], "args": {"cut": {"type": "number"}},
        "per_vector": [{"name": "hot", "expr": {"gt": [{"var": "t"}, {"var": "cut"}]}}],
        "aggregate": {"op": "share_true", "of": "hot"}, "min_vectors": 3,
    }

    def test_location_signal_skips_null_rows(self):
        rows = [{"t": 38}, {"t": 38}, {"t": 30}, {"t": 30}, {"t": None}]
        r = E.evaluate_signal(self.SHARE, rows=rows, args={"cut": 35})
        self.assertEqual((r["status"], r["value"], r["used"], r["total"]), ("ok", 0.5, 4, 5))

    def test_too_few_usable_rows_is_unknown_not_zero(self):
        r = E.evaluate_signal(self.SHARE, rows=[{"t": 38}, {"t": None}, {"t": None}], args={"cut": 35})
        self.assertEqual((r["status"], r["value"]), ("unknown", None))
        self.assertIn("1 of 3 rows usable", r["reason"])

    def test_unknown_argument_is_unknown_and_default_is_used(self):
        r = E.evaluate_signal(self.SHARE, rows=[{"t": 38}] * 3, args={"cut": None})
        self.assertEqual(r["status"], "unknown")
        self.assertIn("cut", r["reason"])
        with_default = {**self.SHARE, "args": {"cut": {"type": "number", "default": 35}}}
        self.assertEqual(E.evaluate_signal(with_default, rows=[{"t": 38}] * 3)["value"], 1.0)

    def test_aggregate_of_a_raw_variable(self):
        peak = {"id": "peak", "needs": ["t"], "aggregate": {"op": "max", "of": "t"}}
        self.assertEqual(E.evaluate_signal(peak, rows=[{"t": 31}, {"t": 36.5}, {"t": None}])["value"], 36.5)

    def test_variety_signal(self):
        tall = {"id": "tall", "side": "variety", "attributes": ["stem"], "expr": {"in": [{"var": "stem"}, ["long"]]}}
        self.assertTrue(E.evaluate_signal(tall, attrs={"stem": "long"})["value"])
        self.assertFalse(E.evaluate_signal(tall, attrs={"stem": "short"})["value"])
        self.assertEqual(E.evaluate_signal(tall, attrs={"stem": None})["status"], "unknown")

    def test_validation(self):
        for expected, mutate in {
            "'needs' must be": lambda s: s.pop("needs"),
            "aggregate.op must be": lambda s: s["aggregate"].update(op="median"),
            "is not a per_vector name": lambda s: s["aggregate"].update(of="zzz"),
            "uses unknown variable(s) ['ghost']": lambda s: s["per_vector"][0].update(expr={"gt": [{"var": "ghost"}, 1]}),
            "clash with variables": lambda s: s.update(args={"t": {}}),
            "'side' must be": lambda s: s.update(side="farmer"),
        }.items():
            signal = json.loads(json.dumps(self.SHARE))
            mutate(signal)
            with self.assertRaises(E.RuleError) as cm:
                E.validate_signal(signal, "s.json")
            self.assertIn(expected, str(cm.exception))
            self.assertIn("s.json", str(cm.exception))


class FrameTests(unittest.TestCase):
    def test_derived_variable_is_filled_and_unknown_stays_unknown(self):
        frame = Frame([{"s3_rainfall_mm": 100.0, "s4_rainfall_mm": 50.0},
                       {"s3_rainfall_mm": 100.0, "s4_rainfall_mm": None}], config=SHORT, catalog=parked_catalog())
        frame.ensure(["pre_flowering_rainfall_mm"])
        self.assertEqual([r["pre_flowering_rainfall_mm"] for r in frame.rows], [150.0, None])
        self.assertEqual(frame.coverage("pre_flowering_rainfall_mm"), (1, 2))
        self.assertEqual(frame.source_ids["pre_flowering_rainfall_mm"], "derived")

    def test_variable_nobody_provides_is_noted_not_defaulted(self):
        frame = Frame([{"x": 1}], config=SHORT, catalog=parked_catalog())
        frame.ensure(["sunspot_count"])
        self.assertIsNone(frame.rows[0]["sunspot_count"])
        self.assertIn("no source provides", frame.notes["sunspot_count"])

    def test_rows_are_copied(self):
        original = [{"s3_rainfall_mm": 1.0, "s4_rainfall_mm": 2.0}]
        Frame(original, config=SHORT, catalog=parked_catalog()).ensure(["pre_flowering_rainfall_mm"])
        self.assertNotIn("pre_flowering_rainfall_mm", original[0])


class CatalogTests(unittest.TestCase):
    def test_shipped_catalogue_describes_itself(self):
        # Shipped: only what the seven filters use.
        cat = get_catalog("rice")
        self.assertEqual(sorted(cat.rules), ["dry_before_flowering", "heat_and_drought_together", "heat_at_anthesis", "land_water_depth", "rain_until_harvest", "transplant_shock", "water_fit"])
        self.assertEqual(sorted(cat.attributes), ["drought_class", "heat_class", "irrigation_class", "stem_class"])
        self.assertEqual(sorted(cat.sources), ["derived", "era5_anthesis", "era5_establishment", "era5_stage"])
        variables = {v["variable"]: v for v in cat.describe_variables(SHORT)}
        self.assertEqual(variables["s5_temp_max_C"]["source"], "era5_stage")
        self.assertEqual(variables["s5_anthesis_tmax_C"]["source"], "era5_anthesis")
        signals = {s["id"]: s for s in cat.describe_signals()}
        self.assertEqual(len(signals), 14)
        self.assertTrue(all(s["used_by"] for s in signals.values()), "a shipped signal no rule uses")
        self.assertEqual(signals["anthesis_tmax_exceed_share"]["used_by"], ["heat_at_anthesis"])
        # Parked: still valid and loadable together with the shipped files.
        parked = parked_catalog()
        variables = {v["variable"]: v for v in parked.describe_variables(SHORT)}
        self.assertEqual(variables["pre_flowering_rainfall_mm"]["source"], "derived")
        self.assertEqual(variables["s3_day_length_h"]["source"], "solar")
        self.assertEqual({s["id"]: s for s in parked.describe_signals()}["stem_is_tall"]["side"], "variety")
        self.assertEqual({s["id"]: s for s in parked.describe_signals()}["flowering_tmax_exceed_share"]["used_by"],
                         ["heat_at_anthesis", "heat_at_flowering"])
        meta = E.rule_metadata(parked.rules["heat_at_flowering"], parked)
        self.assertEqual(meta["variety_inputs"]["heat_class"]["sources"],
                         ["agronomic_attributes.tolerance_heat", "agronomic_attributes.tolerance_temperature"])
        self.assertEqual([s["as"] for s in meta["signals"]], ["overheat_share", "peak_tmax"])

    def test_broken_links_fail_at_load_naming_the_file(self):
        rule = {"id": "r", "name": "R", "decision": {"when": True, "effect": {"type": "flag"}}}
        peak = {"id": "p", "needs": ["s5_temp_max_C"], "aggregate": {"op": "max", "of": "s5_temp_max_C"}}
        cases = {
            "names unknown signal 'nope'": {"definitions/r.json": {**rule, "uses": [{"signal": "nope"}]}},
            "unknown attribute(s) ['wing_span']": {"definitions/r.json": {**rule, "variety": ["wing_span"]}},
            "must bind argument(s) ['threshold_c']":
                {"definitions/r.json": {**rule, "uses": [{"signal": "flowering_tmax_exceed_share"}]}},
            "passes argument(s) ['colour']":
                {"definitions/r.json": {**rule, "uses": [{"signal": "flowering_tmax_peak", "with": {"colour": 1}}]}},
            "decision.when uses unknown name(s) ['ghost']":
                {"definitions/r.json": {**rule, "decision": {"when": {"var": "ghost"}, "effect": {"type": "flag"}}}},
            "list them under 'variety'": {"definitions/r.json": {**rule, "uses": [{"signal": "stem_is_tall"}]}},
            "needs variable(s) ['s5_moonlight']": {"signals/p.json": {**peak, "needs": ["s5_moonlight"],
                                                   "aggregate": {"op": "max", "of": "s5_moonlight"}}},
            "is already provided by source": {"sources/dup.json": {
                "id": "dup", "loader": "expr", "provides": {"s5_temp_max_C": {"expr": 1}}}},
            "'loader' must be one of": {"sources/odd.json": {"id": "odd", "loader": "telepathy"}},
            "that no source provides": {"sources/bad.json": {
                "id": "bad", "loader": "expr", "provides": {"y": {"expr": {"var": "never_defined"}}}}},
        }
        for expected, extra in cases.items():
            with tempfile.TemporaryDirectory() as d, self.assertRaises(E.RuleError, msg=expected) as cm:
                temp_catalog(Path(d), extra)
            self.assertIn(expected, str(cm.exception))
            self.assertIn(Path(next(iter(extra))).name, str(cm.exception))


class CropScopeTests(unittest.TestCase):
    """Rules and signals differ by crop: common/ + crops/<crop>/ per catalogue."""

    WHEAT_SOURCE = {   # wheat's own dataset; rice's catalogue never sees it
        "id": "wheat_grain_fill", "loader": "csv_vector", "kind": "climate",
        "path": "era5/does_not_exist/wheat_{year}_on{offset}.csv", "provides": {"grain_fill_tmax_C": {"unit": "C"}}}
    WHEAT_SIGNAL = {   # same id as rice's, but wheat's own definition (reads a different variable)
        "id": "flowering_tmax_exceed_share", "needs": ["grain_fill_tmax_C"], "args": {"threshold_c": {}},
        "per_vector": [{"name": "hot", "expr": {"gt": [{"var": "grain_fill_tmax_C"}, {"var": "threshold_c"}]}}],
        "aggregate": {"op": "share_true", "of": "hot"}}
    WHEAT_RULE = {
        "id": "heat_at_flowering", "name": "Wheat: terminal heat",
        "uses": [{"signal": "flowering_tmax_exceed_share", "as": "hot_share", "with": {"threshold_c": 30}}],
        "decision": {"when": {"ge": [{"var": "hot_share"}, 0.5]}, "effect": {"type": "flag"}}}

    def test_shipped_layout(self):
        self.assertEqual(available_crops(), ["rice"])
        rice, common = get_catalog("rice"), get_catalog(None)
        self.assertEqual(rice.scope_of("definitions", "heat_at_anthesis"), "rice")
        self.assertEqual(rice.scope_of("attributes", "heat_class"), "common")
        self.assertEqual(rice.scope_of("signals", "anthesis_tmax_peak"), "rice")
        self.assertEqual(rice.files["signals"]["anthesis_tmax_peak"], "crops/rice/signals/anthesis_tmax_peak.json")
        # what is common is in every catalogue; what is rice's is only in rice's
        self.assertEqual(common.rules, {})
        self.assertIn("heat_class", common.attributes)
        self.assertNotIn("stem_class", common.attributes)
        self.assertIs(get_catalog("Rice"), rice)   # crop names are case-insensitive
        self.assertEqual(E.rule_metadata(rice.rules["heat_at_anthesis"], rice)["scope"], "rice")

    def test_a_crop_without_a_folder_gets_only_what_is_common(self):
        maize = get_catalog("maize")
        self.assertEqual((maize.rules, sorted(maize.signals), sorted(maize.attributes)),
                         ({}, ["drought_not_tolerant"], ["drought_class", "heat_class", "irrigation_class"]))

    def test_two_crops_can_use_the_same_ids_independently(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            extra = {"crops/wheat/sources/wheat_grain_fill.json": self.WHEAT_SOURCE,
                     "crops/wheat/signals/flowering_tmax_exceed_share.json": self.WHEAT_SIGNAL,
                     "crops/wheat/definitions/heat_at_flowering.json": self.WHEAT_RULE}
            rice, wheat = temp_catalog(tmp, extra, crop="rice"), temp_catalog(tmp, extra, crop="wheat")
            self.assertEqual(available_crops(tmp), ["rice", "wheat"])
            self.assertEqual(sorted(wheat.rules), ["heat_at_flowering"])
            self.assertEqual(wheat.rules["heat_at_flowering"]["name"], "Wheat: terminal heat")
            self.assertEqual(wheat.rules["heat_at_flowering"]["applies_to"], {"crop": ["wheat"]})   # from its folder
            self.assertEqual(wheat.signals["flowering_tmax_exceed_share"]["needs"], ["grain_fill_tmax_C"])
            self.assertNotIn("wheat_grain_fill", rice.sources)
            self.assertEqual(rice.signals["flowering_tmax_exceed_share"]["needs"], ["s5_temp_max_C"])
            self.assertNotIn("stem_is_tall", wheat.signals)          # rice's, not wheat's
            self.assertIn("drought_not_tolerant", wheat.signals)     # common
            rows = [{"grain_fill_tmax_C": 32.0}] * 3
            run = lambda crop: E.evaluate_rule(wheat.rules["heat_at_flowering"], crop=crop, traits={},  # noqa: E731
                                               vectors=rows, catalog=wheat)
            self.assertEqual(run("wheat")["status"], "flagged")
            self.assertEqual(run("rice")["status"], "not_applicable")   # a wheat rule never judges rice

    def test_a_crop_cannot_silently_redefine_something_common(self):
        clash = {"id": "heat_class", "sources": ["agronomic_attributes.something_else"]}
        with tempfile.TemporaryDirectory() as d, self.assertRaises(E.RuleError) as cm:
            temp_catalog(Path(d), {"crops/rice/attributes/heat_class.json": clash})
        self.assertIn("already defined in common/attributes/heat_class.json", str(cm.exception))
        self.assertIn("crops/rice/attributes/heat_class.json", str(cm.exception))

    def test_a_rule_filed_under_the_wrong_crop_is_rejected(self):
        rule = {"id": "r", "name": "R", "applies_to": {"crop": ["wheat"]},
                "decision": {"when": True, "effect": {"type": "flag"}}}
        with tempfile.TemporaryDirectory() as d, self.assertRaises(E.RuleError) as cm:
            temp_catalog(Path(d), {"crops/rice/definitions/r.json": rule})
        self.assertIn("lives under crops/rice/ but applies_to.crop is ['wheat']", str(cm.exception))


class TableSourceTests(unittest.TestCase):
    """The worked example from docs/RULES.md: a second dataset (morning
    temperature at anthesis) added with JSON only, on synthetic data."""

    SIGNAL = {
        "id": "flowering_morning_exceed_share", "needs": ["s5_morning_temp_max_C"],
        "args": {"threshold_c": {"type": "number"}},
        "per_vector": [{"name": "hot", "expr": {"gt": [{"var": "s5_morning_temp_max_C"}, {"var": "threshold_c"}]}}],
        "aggregate": {"op": "share_true", "of": "hot"}, "min_vectors": 3,
    }
    RULE = {
        "id": "morning_heat_at_anthesis", "name": "Morning heat at anthesis",
        "uses": [{"signal": "flowering_morning_exceed_share", "as": "hot_share", "with": {"threshold_c": 37}}],
        "decision": {"when": {"ge": [{"var": "hot_share"}, 0.4]},
                     "effect": {"type": "flag", "reason": "above 37C on {hot_share:.0%} of mornings"}},
    }

    def catalog(self, tmp: Path, source: dict):
        return temp_catalog(tmp, {"sources/era5_hourly_morning.json": source,
                                  "signals/flowering_morning_exceed_share.json": self.SIGNAL,
                                  "definitions/morning_heat_at_anthesis.json": self.RULE})

    def run_rule(self, cat, rows):
        return E.evaluate_rule(cat.rules["morning_heat_at_anthesis"], crop="rice", traits={}, vectors=rows,
                               catalog=cat, config=SHORT)

    def test_one_file_per_year_and_offset(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            for year in (2023, 2024):
                for offset in (0, 1, 2):
                    hot = 38.5 if (year == 2024 or offset == 0) else 34.0   # 4 of 6 cases hot
                    write_csv(tmp / f"morning_{year}_short_rice_on{offset}.csv",
                              ["ADM2_CODE", "s5_morning_temp_max_C"], [["101", hot], ["202", 30.0]])
            cat = self.catalog(tmp, {
                "id": "era5_hourly_morning", "loader": "csv_vector", "kind": "climate",
                "path": (tmp / "morning_{year}_{duration}_{crop}_on{offset}.csv").as_posix(),
                "provides": {"s5_morning_temp_max_C": {"unit": "C"}}})
            r = self.run_rule(cat, base_rows("101"))
            self.assertEqual((r["status"], r["reason"]), ("flagged", "above 37C on 67% of mornings"))
            self.assertEqual(r["signals"][0]["sources"], ["era5_hourly_morning"])
            self.assertEqual(self.run_rule(cat, base_rows("202"))["status"], "passed")
            # a district the dataset does not cover is not "passed"
            self.assertEqual(self.run_rule(cat, base_rows("999"))["status"], "not_applicable")

    def test_dataset_not_built_yet_is_not_applicable_and_says_which_source(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            cat = self.catalog(tmp, {
                "id": "era5_hourly_morning", "loader": "csv_vector", "kind": "climate",
                "path": (tmp / "missing" / "morning_{year}_{duration}_{crop}_on{offset}.csv").as_posix(),
                "provides": {"s5_morning_temp_max_C": {"unit": "C"}}})
            r = self.run_rule(cat, base_rows("101"))
            self.assertEqual((r["status"], r["reason"]), ("not_applicable", "no usable climate data for this district"))
            self.assertIn("no data from source era5_hourly_morning", r["signals"][0]["reason"])

    def test_single_file_with_year_and_offset_columns(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            write_csv(tmp / "morning.csv", ["district_code", "yr", "off", "tmax_am"],
                      [["101", y, o, 39.0] for y in (2023, 2024) for o in (0, 1, 2)])
            cat = self.catalog(tmp, {
                "id": "era5_hourly_morning", "loader": "csv_vector", "kind": "climate",
                "path": (tmp / "morning.csv").as_posix(), "key": "district_code",
                "year_column": "yr", "offset_column": "off",
                "provides": {"s5_morning_temp_max_C": {"column": "tmax_am"}}})
            rows = [dict(r, district_code=r["ADM2_CODE"]) for r in base_rows("101")]
            self.assertEqual(self.run_rule(cat, rows)["status"], "flagged")

    def test_district_grain_csv_and_json(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            write_csv(tmp / "soil.csv", ["ADM2_CODE", "ph"], [["101", 8.4], ["202", ""]])
            (tmp / "labels.json").write_text(json.dumps(
                {"k": 25, "districts": [{"adm2_code": 101, "dominant_cluster": 7}]}), encoding="utf-8")
            cat = temp_catalog(tmp, {
                "sources/soil_ph.json": {"id": "soil_ph", "loader": "csv_district", "kind": "soil",
                                         "path": (tmp / "soil.csv").as_posix(),
                                         "provides": {"soil_ph": {"column": "ph"}}},
                "sources/soil_cluster.json": {"id": "soil_cluster", "loader": "csv_district", "kind": "soil",
                                              "path": (tmp / "labels.json").as_posix(), "records": "districts",
                                              "key": "adm2_code",
                                              "provides": {"soil_cluster": {"column": "dominant_cluster"}}}})
            self.assertEqual(cat.sources["soil_ph"].grain, "district")
            frame = Frame([dict(r, adm2_code=r["ADM2_CODE"]) for r in base_rows("101") + base_rows("202")],
                          config=SHORT, catalog=cat)
            frame.ensure(["soil_ph", "soil_cluster"])
            self.assertEqual({r["soil_ph"] for r in frame.rows}, {8.4, None})      # empty cell is unknown
            self.assertEqual({r["soil_cluster"] for r in frame.rows}, {7.0, None})  # district 202 not in the file


class SolarTests(unittest.TestCase):
    def test_known_day_lengths_and_sunrises(self):
        solstice = date(2025, 6, 21)
        delhi = solar_day(solstice, 28.61, 77.21)
        trivandrum = solar_day(solstice, 8.52, 76.94)
        self.assertAlmostEqual(delhi[0], 13.97, delta=0.05)        # 13 h 58 min
        self.assertAlmostEqual(trivandrum[0], 12.63, delta=0.05)   # 12 h 38 min
        self.assertAlmostEqual(delhi[1], 5 + 24 / 60, delta=0.05)  # 05:24 IST
        # one time zone: the sun rises almost two hours later on the clock in Kachchh than in upper Assam
        bhuj, dibrugarh = solar_day(solstice, 23.25, 69.67), solar_day(solstice, 27.47, 94.91)
        self.assertGreater(bhuj[1] - dibrugarh[1], 1.5)

    def test_stage_windows_on_a_frame(self):
        cat = parked_catalog()
        north = Frame(base_rows(latitude_deg=30.0, longitude_deg=76.0), config=SHORT, catalog=cat)
        south = Frame(base_rows(latitude_deg=10.0, longitude_deg=76.0), config=SHORT, catalog=cat)
        for frame in (north, south):
            frame.ensure(["s3_day_length_h", "s5_sunrise_ist_h"])
        # kharif days are longer further north; every row gets a value
        self.assertTrue(all(n["s3_day_length_h"] > s["s3_day_length_h"] + 0.5 for n, s in zip(north.rows, south.rows)))
        self.assertEqual(north.coverage("s5_sunrise_ist_h"), (6, 6))
        # a later onset offset moves the window, so the value changes
        self.assertNotEqual(north.rows[0]["s3_day_length_h"], north.rows[2]["s3_day_length_h"])

    def test_without_a_position_or_dates_the_value_is_unknown(self):
        frame = Frame([{"year": 2024.0, "monsoon_onset_week": None, "latitude_deg": 20.0, "longitude_deg": 78.0}],
                      config=SHORT, catalog=parked_catalog())
        frame.ensure(["s3_day_length_h"])
        self.assertIsNone(frame.rows[0]["s3_day_length_h"])


class SourceFrameRuleTests(unittest.TestCase):
    """A rule that compares the target district with the source district."""

    TRAIT = {"agronomic_attributes.photoperiod_sensitivity": "Sensitive"}

    def run_rule(self, target_lat, source_lat, traits=None, with_source=True):
        cat = parked_catalog()
        return E.evaluate_rule(
            cat.rules["photoperiod_day_length_shift"], crop="rice", traits=self.TRAIT if traits is None else traits,
            vectors=base_rows(latitude_deg=target_lat, longitude_deg=78.0),
            source_vectors=base_rows(latitude_deg=source_lat, longitude_deg=78.0) if with_source else None,
            catalog=cat, config=SHORT)

    def test_flags_a_large_day_length_shift(self):
        r = self.run_rule(target_lat=31.0, source_lat=10.0)
        self.assertEqual(r["status"], "flagged")
        self.assertGreater(r["values"]["target_day_length_h"], r["values"]["source_day_length_h"] + 0.5)
        self.assertEqual({s["as"]: s["on"] for s in r["signals"]},
                         {"target_day_length_h": "target", "source_day_length_h": "source"})

    def test_passes_nearby_latitudes_and_insensitive_varieties(self):
        self.assertEqual(self.run_rule(target_lat=18.5, source_lat=17.5)["status"], "passed")
        self.assertEqual(self.run_rule(31.0, 10.0, {"agronomic_attributes.photoperiod_sensitivity": "insensitive"})["status"], "passed")

    def test_needs_the_trait_and_the_source_district(self):
        r = self.run_rule(31.0, 10.0, traits={})
        self.assertEqual((r["status"], r["missing"]), ("not_applicable", ["photoperiod_sensitivity"]))
        r = self.run_rule(31.0, 10.0, with_source=False)
        self.assertEqual(r["status"], "not_applicable")
        self.assertIn("no source district data", r["signals"][1]["reason"])


class CombinationTests(unittest.TestCase):
    """`at_least` over signals, with one signal's dataset missing."""

    def test_optional_signal_does_not_block_the_rule(self):
        hot = {"id": "hot", "needs": ["t"], "args": {"cut": {}},
               "per_vector": [{"name": "h", "expr": {"gt": [{"var": "t"}, {"var": "cut"}]}}],
               "aggregate": {"op": "share_true", "of": "h"}}
        rule = {"id": "two_of_three", "name": "Two of three",
                "uses": [{"signal": "hot", "as": "a", "with": {"cut": 30}},
                         {"signal": "hot", "as": "b", "with": {"cut": 35}},
                         {"signal": "ghost_share", "as": "c", "optional": True}],
                "decision": {"when": {"at_least": [2, [{"ge": [{"var": "a"}, 0.5]}, {"ge": [{"var": "b"}, 0.5]},
                                                      {"ge": [{"var": "c"}, 0.5]}]]},
                             "effect": {"type": "flag"}}}
        ghost = {"id": "ghost_share", "needs": ["ghost"], "aggregate": {"op": "mean", "of": "ghost"}}
        extra = {"sources/t.json": {"id": "t_src", "loader": "csv_district", "path": "nowhere/t.csv",
                                    "provides": {"t": {}, "ghost": {}}},
                 "signals/hot.json": hot, "signals/ghost_share.json": ghost, "definitions/two_of_three.json": rule}
        with tempfile.TemporaryDirectory() as d:
            cat = temp_catalog(Path(d), extra)
            run = lambda t: E.evaluate_rule(cat.rules["two_of_three"], crop=None, traits={},  # noqa: E731
                                            vectors=[{"t": t}] * 3, catalog=cat)
            self.assertEqual(run(40)["status"], "flagged")          # a and b true: the unknown c cannot matter
            self.assertEqual(run(20)["status"], "passed")           # a and b false: c cannot rescue it
            self.assertEqual(run(32)["status"], "not_applicable")   # one true: it depends on the unknown
            cat.rules["two_of_three"]["uses"][2].pop("optional")
            self.assertEqual(run(40)["status"], "not_applicable")   # a required signal with no data blocks


@unittest.skipUnless((STAGE_FEATURES_DIR / "era5_stage_features_2023_short_rice_on0.csv").exists()
                     and (STAGE_FEATURES_DIR / "era5_stage_features_2024_short_rice_on0.csv").exists(),
                     "ERA5 stage features not present")
class RealDataTests(unittest.TestCase):
    def test_frame_from_stage_features(self):
        cat = parked_catalog()
        frame = build_frame("Karimnagar", [2023, 2024], SHORT, catalog=cat)
        self.assertEqual(len(frame.rows), 6)
        frame.ensure(["pre_flowering_rainfall_mm", "s3_day_length_h"])
        for row in frame.rows:
            self.assertAlmostEqual(row["pre_flowering_rainfall_mm"], row["s3_rainfall_mm"] + row["s4_rainfall_mm"])
            self.assertTrue(12.3 < row["s3_day_length_h"] < 13.3, row["s3_day_length_h"])   # 18.5 N in July-August


if __name__ == "__main__":
    unittest.main()
