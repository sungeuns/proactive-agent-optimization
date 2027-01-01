"""Offline replays of the isolated SQL and independent guest observations."""

import json
import unittest

from optional.trail_woo import REPORT, RESOLVED, grade


class TrailWoo(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(REPORT.read_bytes())
        self.events = self.data["events"]

    def test_cost_and_separate_publisher_controls(self):
        measures = grade(self.data)
        rules = measures["methods"]
        direct = rules["all"]
        self.assertEqual(direct["gets"], len(self.events))
        self.assertEqual(direct["sql"], sum(r["reference"]["sql"] for r in self.events))
        self.assertEqual(
            rules["live"]["gets"], sum(r["publisher_get"] for r in self.events)
        )
        self.assertEqual(rules["live"]["paused"], rules["add_scan"]["paused"])
        self.assertLess(
            len(rules["add_scan"]["stale_ticks"]), len(rules["live"]["stale_ticks"])
        )
        self.assertGreater(rules["add_scan"]["gets"], rules["live"]["gets"])
        self.assertEqual(
            rules["add_scan"]["sql"],
            len(self.events)
            + sum(
                self.events[i]["reference"]["sql"]
                for i in rules["add_scan"]["selected"]
            ),
        )

    def test_all_durable_raw_controls(self):
        rules = grade(self.data)["methods"]
        raw = [i for i, r in enumerate(self.events) if r["action"].startswith("raw-")]
        self.assertEqual(len(raw), 10)
        for i in raw:
            self.assertNotIn(i, rules["stamps"]["selected"])
            self.assertNotIn(i, rules["live"]["selected"])
            self.assertIn(i, rules["add_scan"]["selected"])

    def test_subinterval_change_cannot_be_recovered_by_polling(self):
        t = self.data["transient"]
        i = next(i for i, e in enumerate(self.events) if e["action"] == "transient")
        a, b = self.events[i - 1 : i + 1]
        self.assertLessEqual(a["reference"]["end"], t["start"])
        self.assertLess(t["end"], b["at"])
        self.assertEqual(a["scan"]["state"], b["scan"]["state"])
        self.assertEqual(a["reference"]["first"], b["reference"]["first"])
        self.assertNotEqual(t["cart"]["total"], b["reference"]["first"])

    def test_time_only_transition_and_publisher_pause(self):
        start = self.data["sale"]["start"] * 1000
        end = self.data["sale"]["end"] * 1000
        rules = grade(self.data)["methods"]
        active = [
            i
            for i, e in enumerate(self.events)
            if start <= e["at"] and e["reference"]["end"] < end
        ]
        self.assertTrue(active)
        self.assertTrue(all(self.events[i]["publisher"] == "edge" for i in active))
        self.assertTrue(
            any(self.events[i]["reference"]["listed"] == 93000 for i in active)
        )
        self.assertTrue(set(active).isdisjoint(rules["add_scan"]["selected"]))
        self.assertEqual(len({self.events[i]["scan"]["state"] for i in active}), 1)
        self.assertGreater(len({self.events[i]["scan"]["phase"] for i in active}), 1)

    def test_private_product_is_incomplete(self):
        i = next(i for i, e in enumerate(self.events) if e["action"] == "raw-private")
        self.assertEqual(self.events[i]["reference"]["digest"], "incomplete")
        self.assertIn(i, grade(self.data)["methods"]["live"]["stale_ticks"])
        self.assertEqual(grade(self.data)["methods"]["add_scan"]["incomplete"], 1)

    def test_option_read_is_not_a_guest_confirmation(self):
        d = json.loads(RESOLVED.read_bytes())
        rules = grade(d)["methods"]
        self.assertEqual(
            [
                d["events"][i]["action"]
                for i in rules["add_options"]["missed_transitions"]
            ],
            ["conditional-on", "conditional-off"],
        )
        self.assertLess(
            len(rules["add_options"]["stale_ticks"]),
            len(rules["add_scan"]["stale_ticks"]),
        )

    def test_timestamps_cannot_be_substituted_for_a_snapshot(self):
        i = next(i for i, r in enumerate(self.events) if r["action"] == "raw-rate")
        self.events[i]["scan"]["state"] = self.events[i - 1]["scan"]["state"]
        with self.assertRaises(ValueError):
            grade(self.data)

    def test_cart_disagreement_rejected(self):
        self.events[0]["cart"]["total"] += 1
        with self.assertRaises(ValueError):
            grade(self.data)
