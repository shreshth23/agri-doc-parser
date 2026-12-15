"""Run: python -m unittest tools.rules.test_evidence -v

Evidence cards, the heat_at_anthesis filter on a synthetic morning dataset, and
the dataset builder.
"""

import copy
import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tools.era5 import build_anthesis as B
from tools.rules import engine as E
from tools.rules.catalog import get_catalog
from tools.rules.test_signals import SHORT, base_rows, parked_catalog, temp_catalog, write_csv

RULE = "heat_at_anthesis"
CARD = "rice__heat__anthesis_sterility__001"
HEAT = "agronomic_attributes.tolerance_heat"


def morning_catalog(tmp: Path, values: dict):
    """The shipped rice catalogue reading a synthetic flowering-hours dataset.
    `values` is {district code: temperature} for every year and offset."""
    for year in (2023, 2024):
        for offset in (0, 1, 2):
            write_csv(tmp / f"anthesis_{year}_short_rice_on{offset}.csv", ["ADM2_CODE", "s5_anthesis_tmax_C"],
                      [[code, value] for code, value in values.items()])
    return temp_catalog(tmp, {"sources/era5_anthesis.json": {
        "id": "era5_anthesis", "loader": "csv_vector", "kind": "anthesis temperature",
        "path": (tmp / "anthesis_{year}_{duration}_{crop}_on{offset}.csv").as_posix(),
        "provides": {"s5_anthesis_tmax_C": {"unit": "C"}}}})


def run(cat, code="101", heat="sensitive", **row):
    traits = {HEAT: heat} if heat else {}
    return E.evaluate_rule(cat.rules[RULE], crop="rice", traits=traits, vectors=base_rows(code, **row), catalog=cat, config=SHORT)


class CardValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.card = get_catalog("rice").cards[CARD]

    def edited(self, edit):
        card = copy.deepcopy(self.card)
        edit(card)
        return card

    def assert_bad(self, edit, message):
        with self.assertRaisesRegex(E.RuleError, message):
            E.validate_card(self.edited(edit), "card.json")

    def test_shipped_card_is_valid_and_linked(self):
        E.validate_card(self.card, "card.json")
        self.assertEqual(get_catalog("rice").rules[RULE]["card"], CARD)

    def test_bad_cards_are_rejected(self):
        self.assert_bad(lambda c: c.pop("sources"), "sources")
        self.assert_bad(lambda c: c.update(confounders=[]), "confounders")
        self.assert_bad(lambda c: c["diagnostic_signals"][0].update(direction="maybe"), "direction")
        self.assert_bad(lambda c: c["diagnostic_signals"][0].update(interaction_with=["sig_9"]), "unknown signal")
        self.assert_bad(lambda c: c["diagnostic_signals"][1].update(signal_id="sig_01"), "signal_id")
        self.assert_bad(lambda c: c["diagnostic_signals"][0].update(active_when={"nosuchop": []}), "")

    def test_broken_links_fail_at_load(self):
        with tempfile.TemporaryDirectory() as d:
            bad = self.edited(lambda c: c["diagnostic_signals"][0].update(binding="not_a_binding"))
            with self.assertRaisesRegex(E.RuleError, "does not use"):
                temp_catalog(Path(d), {f"evidence/{CARD}.json": bad})
        with tempfile.TemporaryDirectory() as d:
            bad = self.edited(lambda c: c["diagnostic_signals"][0].update(active_when={"var": "nonsense"}))
            with self.assertRaisesRegex(E.RuleError, "unknown name"):
                temp_catalog(Path(d), {f"evidence/{CARD}.json": bad})
        with tempfile.TemporaryDirectory() as d:
            bad = self.edited(lambda c: c["missing_variable_questions"][0].update(missing_variable="made_up"))
            with self.assertRaisesRegex(E.RuleError, "variables.json"):
                temp_catalog(Path(d), {f"evidence/{CARD}.json": bad})
        with tempfile.TemporaryDirectory() as d:
            rule = copy.deepcopy(get_catalog("rice").rules[RULE])
            rule["card"] = "no_such_card"
            with self.assertRaisesRegex(E.RuleError, "unknown evidence card"):
                temp_catalog(Path(d), {f"definitions/{RULE}.json": rule})

    def test_metadata_takes_evidence_from_the_card(self):
        cat = get_catalog("rice")
        meta = E.rule_metadata(cat.rules[RULE], cat)
        self.assertEqual(meta["card"]["id"], CARD)
        self.assertTrue(any("Deb" in e for e in meta["evidence"]))
        self.assertTrue(any("panicle" in c for c in meta["caveats"]))
        parked = parked_catalog()
        self.assertIsNone(E.rule_metadata(parked.rules["heat_at_flowering"], parked)["card"])


class HeatAtAnthesisTests(unittest.TestCase):
    def test_flags_only_past_the_class_limit(self):
        with tempfile.TemporaryDirectory() as d:
            cat = morning_catalog(Path(d), {"101": 37.0})
            r = run(cat, heat="sensitive")
            self.assertEqual(r["status"], "flagged")
            self.assertIn("exceeds 33C", r["reason"])
            self.assertEqual(run(cat, heat="moderate")["status"], "flagged")
            self.assertEqual(run(cat, heat="tolerant")["status"], "passed")

    def test_flag_never_excludes_and_keeps_the_score(self):
        with tempfile.TemporaryDirectory() as d:
            r = run(morning_catalog(Path(d), {"101": 40.0}))
            self.assertEqual(E.summarize_row([r]), {"excluded": False, "flagged": 1, "score_factor": 1.0})

    def test_flags_narrow_with_tolerance(self):
        with tempfile.TemporaryDirectory() as d:
            cat = morning_catalog(Path(d), {str(100 + t): float(t) for t in range(28, 44)})
            flagged = {c: {code for code in (str(100 + t) for t in range(28, 44))
                           if run(cat, code, heat=c)["status"] == "flagged"}
                       for c in ("sensitive", "moderate", "tolerant")}
            self.assertLess(flagged["tolerant"], flagged["moderate"])
            self.assertLess(flagged["moderate"], flagged["sensitive"])

    def test_active_is_true_false_or_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            cat = morning_catalog(Path(d), {"101": 37.0, "102": 25.0})
            hot = run(cat, "101", s5_temp_max_C=20.0)["evidence"]
            self.assertEqual([s["active"] for s in hot["signals"]], [True, False])
            self.assertEqual(hot["summary"]["confirms"], 1)
            cool = run(cat, "102", s5_temp_max_C=40.0)["evidence"]
            self.assertEqual([s["active"] for s in cool["signals"]], [False, True])
            self.assertEqual(cool["summary"]["suggests"], 1)
            no_daily = run(cat, "101")["evidence"]
            self.assertEqual(no_daily["signals"][1]["active"], None)
            self.assertEqual(no_daily["summary"]["unknown"], 1)

    def test_card_does_not_change_the_status(self):
        with tempfile.TemporaryDirectory() as d:
            cat = morning_catalog(Path(d), {"101": 25.0})
            self.assertEqual(run(cat, s5_temp_max_C=40.0)["status"], "passed")   # the daily signal is active, sig_01 is not
            plain = dict(cat.rules[RULE])
            plain.pop("card")
            with_card = E.evaluate_rule(cat.rules[RULE], crop="rice", traits={HEAT: "sensitive"}, vectors=base_rows("101"), catalog=cat, config=SHORT)
            without = E.evaluate_rule(plain, crop="rice", traits={HEAT: "sensitive"}, vectors=base_rows("101"), catalog=cat, config=SHORT)
            self.assertEqual(with_card.pop("evidence")["card"], CARD)
            self.assertEqual(with_card, without)

    def test_no_morning_data_never_falls_back_to_the_daily_maximum(self):
        with tempfile.TemporaryDirectory() as d:
            cat = morning_catalog(Path(d), {"101": 37.0})
            r = run(cat, "999", s5_temp_max_C=45.0)   # hot by the daily value, absent from the morning dataset
            self.assertEqual(r["status"], "not_applicable")
            self.assertIn("anthesis temperature", r["reason"])
            self.assertEqual(r["evidence"]["signals"][0]["active"], None)
            self.assertTrue(r["evidence"]["signals"][1]["active"])

    def test_no_heat_class_says_what_to_ask(self):
        with tempfile.TemporaryDirectory() as d:
            r = run(morning_catalog(Path(d), {"101": 37.0}), heat=None)
            self.assertEqual((r["status"], r["missing"]), ("not_applicable", ["heat_class"]))
            self.assertEqual(r["evidence"]["questions"][0]["missing_variable"], "heat_class")


class BuildAnthesisTests(unittest.TestCase):
    def test_uses_only_the_window_and_only_the_flowering_dates(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            morning, stage, out, crops = tmp / "morning", tmp / "stage", tmp / "out", tmp / "crops"
            for folder in (morning, stage, crops):
                folder.mkdir()
            (crops / "rice_short_kharif.json").write_text(json.dumps({
                "crop": "rice", "duration_class": "Short",
                "stages": [{"slug": "s5", "day_start": 2, "day_end": 3}]}), encoding="utf-8")
            # Onset week 2 means stage 1 starts on 8 January, so flowering is 10-11 January.
            header = ["date", "ADM2_CODE", "t_0830", "t_0930", "t_1030", "t_1130", "t_1330"]
            write_csv(morning / "ERA5_morning_2024.csv", header, [
                ["2024-01-09", "7", 1, 90, 90, 90, 90],     # before flowering
                ["2024-01-10", "7", 80, 30, 31, 32, 85],    # 08:30 and 13:30 are outside the window
                ["2024-01-11", "7", 80, 33, "", 20, 85],    # a blank reading is skipped
                ["2024-01-12", "7", 1, 90, 90, 90, 90],     # after flowering
            ])
            for offset in B.OFFSETS:
                write_csv(stage / f"era5_stage_features_2024_short_rice_on{offset}.csv",
                          ["ADM2_CODE", "monsoon_onset_week"], [["7", 2], ["8", 2], ["9", ""]])
            manifest = B.build([2024], B.DEFAULT_WINDOW, morning_dir=morning, stage_dir=stage, out_dir=out, crops_dir=crops)
            with open(out / "anthesis_2024_short_rice_on0.csv", encoding="utf-8") as f:
                rows = {r["ADM2_CODE"]: r["s5_anthesis_tmax_C"] for r in csv.DictReader(f)}
            self.assertEqual(rows, {"7": "33.0", "8": "", "9": ""})
            self.assertEqual(manifest["window_columns"], ["t_0930", "t_1030", "t_1130"])
            self.assertEqual(manifest["rows_with_value"]["2024"], {"with_value": 3, "total": 9})

    def test_stage_dates_match_the_solar_source(self):
        by_day = {("1", date(2024, 1, 10)): 5.0}
        self.assertEqual(B.window_tmax(by_day, "1", 2024, 2, 2, 2), 5.0)
        self.assertIsNone(B.window_tmax(by_day, "1", 2024, 2, 3, 3))


if __name__ == "__main__":
    unittest.main()
