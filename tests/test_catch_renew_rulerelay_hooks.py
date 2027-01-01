"""Recheck recorded WordPress signals without starting the store."""

import csv
import io
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_rulerelay_hooks as hooks


def fields(raw):
    return {
        int(r["id"]): r for r in csv.DictReader(io.StringIO(raw)) if int(r["id"]) > 3
    }


class RuleRelayHooks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(
            hooks.plug, "shop", side_effect=AssertionError("offline test")
        ):
            cls.data = hooks.frozen()
        cls.steps = {s["name"]: s for s in cls.data["steps"]}
        cls.report = hooks.report(cls.data)

    def test_each_pre_post_matches_next_native_export(self):
        prior = fields(self.data["initial"])
        self.assertFalse(prior)
        for step in self.steps.values():
            current = fields(step["csv"])
            for rows, source in [(step["before"], prior), (step["shutdown"], current)]:
                self.assertEqual(sorted(source), [r[0] for r in rows])
                for n, enabled, priority, start, end, pct in rows:
                    raw = source[n]
                    self.assertEqual(
                        (enabled, priority, start, end),
                        tuple(
                            int(raw[k])
                            for k in ("enabled", "priority", "date_from", "date_to")
                        ),
                    )
                    self.assertEqual(end - start, 600)
                    self.assertEqual(json.loads(raw["filters"])[0]["value"], ["10"])
                    self.assertEqual(
                        json.loads(raw["bulk_adjustments"])["ranges"][0]["value"],
                        str(pct),
                    )
            prior = current
        self.assertEqual(list(prior), [7])

    def test_same_input_controls(self):
        for name in ("same_save", "same_off"):
            s = self.steps[name]
            self.assertEqual(s["before"], s["shutdown"])
            self.assertIn("write_attempt", dict(s["events"]))
        self.assertEqual(self.report["trigger"]["dirty_rule"]["extra"], ["same_save"])
        self.assertEqual(
            self.report["trigger"]["combined"]["extra"], ["same_save", "same_off"]
        )

    def test_administrator_and_application_boundaries(self):
        self.assertEqual(len(self.steps), 14)
        self.assertEqual(self.report["changed"], 12)
        for name, step in self.steps.items():
            tags = [k for k, _ in step["events"]]
            self.assertEqual("early" in tags, name != "outside")
            self.assertTrue(
                {
                    "late",
                    "dirty_product",
                    "save_post_product",
                    "updated_option",
                }.isdisjoint(tags)
            )
            self.assertEqual(tags[-2:], ["shutdown", "sample"])
            if "early" in tags:
                self.assertLess(tags.index("early"), tags.index("write_attempt"))
        self.assertEqual(self.report["trigger"]["early"]["missed"], ["outside"])
        self.assertEqual(self.report["trigger"]["combined"]["hits"], 12)
        self.assertEqual(self.report["trigger"]["combined"]["stale_after"], [])

    def test_individual_and_group_deletion(self):
        self.assertEqual(list(fields(self.steps["reorder"]["csv"])), [5, 6, 4])
        self.assertEqual(list(fields(self.steps["remove"]["csv"])), [6, 4])
        self.assertFalse(fields(self.steps["group_remove"]["csv"]))
        for name in ("remove", "group_remove"):
            self.assertIn("dirty_rule", dict(self.steps[name]["events"]))
        baseline = self.report["trigger"]["dirty_rule"]
        self.assertEqual((baseline["hits"], baseline["probes"]), (7, 8))
        self.assertEqual(
            baseline["missed"], ["off", "on", "reorder", "group_off", "group_on"]
        )
        self.assertEqual(
            baseline["stale_after"],
            ["off", "same_off", "reorder", "group_off", "group_on"],
        )

    def test_timing_units_and_separation(self):
        self.assertEqual(self.report["us"]["read_at_shutdown"], [143, 273, 417])
        self.assertEqual(
            self.report["us"]["dispatch_to_shutdown"], [1981, 13008, 22012]
        )
        self.assertEqual(self.report["us"]["export_cli"], [658681, 684762.5, 731704])
        self.assertLess(
            self.steps["off"]["events"][0][1], self.steps["off"]["events"][1][1]
        )

    def test_reject_wrong_signal_stale_or_corrupted_capture(self):
        for key, value in [
            ("events", [["shutdown", 1], ["sample", 2]]),
            ("ok", False),
            ("shutdown", []),
            ("csv", self.data["initial"]),
            ("requestUs", 1),
        ]:
            changed = deepcopy(self.data)
            changed["steps"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                hooks.verify(changed)
