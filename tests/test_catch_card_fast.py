"""Paired launch delays, calibrated cards and failure boundaries."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_card_fast as audit


class Paired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(audit.run, "measure", side_effect=AssertionError),
            patch.object(audit.cold.run, "measure", side_effect=AssertionError),
            patch.object(audit.cold.run, "initialize", side_effect=AssertionError),
        ):
            cls.old = audit.cold.read()
            cls.doc = audit.read()
            cls.report = audit.grade(cls.doc)
        cls.comp = cls.report["comparison"]

    def test_every_sender_delay_and_receiver_time(self):
        self.assertEqual(len(self.comp["timings"]), 24)
        self.assertEqual(
            self.comp["launches"],
            [
                {"min": 361, "median": 400, "max": 449, "sum": 9544},
                {"min": 52, "median": 76, "max": 85, "sum": 1767},
            ],
        )
        for i, pair in enumerate(self.comp["timings"]):
            for j, doc in enumerate((self.old, self.doc)):
                row = doc["rows"][i // 2]
                self.assertEqual(
                    (pair["name"], pair["attempt"]), (row["name"], i % 2 + 1)
                )
                trial = row["attempts"][i % 2]
                self.assertEqual(pair["prepare_ms"][j], trial["ready"] - trial["start"])
                self.assertEqual(pair["at_ms"][j], trial["at"])
            self.assertLess(pair["prepare_ms"][1], pair["prepare_ms"][0])

    def test_speed_recovers_one_case_and_exposes_a_duplicate(self):
        stats = self.report["methods"]
        self.assertEqual(sum(v["shown"] for v in stats.values()), 74)
        self.assertEqual(sum(v["duplicates"] for v in stats.values()), 10)
        self.assertEqual(sum(v["timely"] for v in stats.values()), 46)
        self.assertEqual(sum(len(row["frames"]) for row in self.doc["rows"]), 1490)
        for arm, changes in self.comp["changes"].items():
            after = arm.startswith("after_")
            self.assertEqual(changes["gained"], ["owner_before"] if after else [])
            self.assertEqual(
                changes["more_duplicates"], ["owner_after"] if after else []
            )
            self.assertEqual(changes["lost"], [])
            self.assertEqual(changes["fewer_duplicates"], [])
            self.assertEqual(changes["short"], [1, 0] if after else [1, 1])
            self.assertEqual(changes["late"], [0, 0])
            self.assertEqual(stats[arm]["unwanted"], 0)
            self.assertEqual(stats[arm]["unknown"], 0)
            self.assertEqual(stats[arm]["eligible"], 8)
            self.assertLessEqual(stats[arm]["gap_ms"], 120)
            event = self.report["cases"]["owner_after"][arm]
            self.assertEqual(event["cards"], 2 if after else 1)
            self.assertEqual(event["peak"], 1)
            self.assertFalse(event["timely"])
            if after:
                self.assertGreaterEqual(event["ms"], 3000)
                self.assertEqual(self.report["cases"]["no_ack"][arm]["peak"], 2)

    def test_reject_different_markup_or_caller_even_if_rendered_result_matches(self):
        script = audit.run.script()
        with (
            patch.object(audit.run, "script", return_value=script + b"\n"),
            self.assertRaises(ValueError),
        ):
            audit.launch()
        replaced = audit.run.bootstrap().replace("os._exit(code)", "return")
        self.assertNotEqual(replaced, audit.run.bootstrap())
        with (
            patch.object(audit.run, "bootstrap", return_value=replaced),
            self.assertRaises(ValueError),
        ):
            audit.launch()

    def test_same_price_same_screen_same_exit_codes(self):
        for path, value in (
            (("version",), "1.2.3.4"),
            (("templates", 0, 1), "a" * 64),
            (("rows", 0, "attempts", 0, "code"), 71),
            (("rows", 1, "source"), "direct"),
            (("rows", 3, "requests", 0, "cap"), 110000),
            (("rows", 7, "requests", 1, "quote", "currency"), "USD"),
        ):
            doc = deepcopy(self.doc)
            dest = doc
            for k in path[:-1]:
                dest = dest[k]
            dest[path[-1]] = value
            with self.subTest(field=path), self.assertRaises(ValueError):
                audit.comparable(self.old, doc)
