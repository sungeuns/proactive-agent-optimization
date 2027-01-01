"""Offline checks for real-time paired Woo price and cart observations."""

import json
import unittest
from copy import deepcopy

from optional import agenda_woo as lab
from optional import agenda_woo_edge as edge
from tools.sale_times import Invalid, unique


def read(report):
    return json.loads(report.read_bytes(), object_pairs_hook=unique)


class ScheduledAction(unittest.TestCase):
    def setUp(self):
        self.data = read(lab.REPORT)
        self.waves = self.data["shops"][0]["waves"]

    def test_independent_read_order_and_counts(self):
        counts = lab.grade(self.data)["counts"]
        self.assertEqual(
            counts,
            {
                "pairs": 102,
                "cart_first": 51,
                "read_only": 82,
                "actions": 24,
                "writes": 14,
                "noops": 10,
                "plain": 90,
                "stored_disagrees": 32,
                "price_flag_conflict": 4,
            },
        )
        for s in self.data["shops"]:
            for wave, key, price in (
                ("start_second", "never", 97500),
                ("active", "never", 97500),
                ("expired", "inverse", 111000),
            ):
                a, b = (s["waves"][wave][key + k] for k in ("", ".reverse"))
                self.assertNotEqual(a["items"][0]["step"], b["items"][0]["step"])
                self.assertEqual(a["id"], b["id"])
                self.assertEqual(lab.endpoints(a), lab.endpoints(b))
                self.assertEqual(lab.endpoints(a)["cart"]["unit"], price)
                self.assertNotEqual(a["before"]["unit"], price)
                self.assertEqual(a["events"], [])

    def test_end_can_commit_before_delayed_start(self):
        end = self.waves["end_second"]
        normal = lab.endpoints(end["native"])
        self.assertEqual(normal["end"]["status"], "complete")
        self.assertEqual(end["native"]["items"][-1]["after"]["unit"], 111000)
        self.assertEqual(normal["cart"]["total"], 100000)
        self.assertTrue(normal["public"]["active"])
        self.assertEqual(
            [r["step"] for r in end["inverse"]["items"][:2]], ["end", "start"]
        )
        later = self.waves["moved_end"]["inverse"]
        self.assertEqual(later["pending"], {"start": None, "end": None})
        self.assertEqual(later["before"]["unit"], 97500)
        self.assertEqual(later["before"]["index"], 97500)
        self.assertEqual(lab.endpoints(later)["cart"]["total"], 113500)

    def test_real_scheduled_job_noops(self):
        edits = self.data["shops"][0]["edit"]
        self.assertEqual(edits["cancel"]["jobs"], {"start": None, "end": None})
        self.assertEqual(
            edits["leftover"]["prior"], {"start": "pending", "end": "pending"}
        )
        self.assertEqual(
            edits["move"]["prior"], {"start": "canceled", "end": "canceled"}
        )
        self.assertFalse(
            lab.endpoints(self.waves["late_start"]["move"])["public"]["active"]
        )
        self.assertTrue(lab.endpoints(self.waves["moved"]["move"])["public"]["active"])
        self.assertEqual(
            lab.endpoints(self.waves["active"]["miss"])["cart"]["total"], 100000
        )
        row = self.waves["save_end"]["miss"]
        self.assertEqual(
            [r["name"] for r in row["events"]],
            ["start-before", "start-after", "end-before", "end-after"],
        )
        self.assertEqual(row["pending"], {"start": None, "end": None})
        self.assertEqual(lab.endpoints(row)["cart"]["total"], 113500)

    def test_formatting_only_suppresses_reconciliation(self):
        for s in self.data["shops"]:
            for w, key, active, early, late in (
                ("active", "never", True, 113500, 100000),
                ("expired", "delayed", False, 100000, 113500),
            ):
                rows = s["waves"][w]
                a = lab.endpoints(rows[key + ".early"])
                b = lab.endpoints(rows[key + ".late"])
                self.assertEqual(a["public"]["active"], active)
                self.assertEqual(b, lab.endpoints(rows[key]))
                self.assertEqual(a["cart"]["total"], early)
                self.assertEqual(b["cart"]["total"], late)
                self.assertEqual(
                    rows[key + ".early"]["before"], rows[key + ".late"]["before"]
                )

    def test_invalid_observation(self):
        for fault in (
            "cart",
            "clock",
            "hollow",
            "job",
            "sku",
            "hook",
            "filter",
            "pending",
            "index",
        ):
            bad = deepcopy(self.data)
            waves = bad["shops"][0]["waves"]
            q = waves["end_second"]["inverse"]
            if fault == "cart":
                q["items"][2]["data"]["total"] += 1
            elif fault == "clock":
                q["done"] += 1000
            elif fault == "hollow":
                q["items"].pop()
            elif fault == "job":
                q["items"][1]["data"]["job"] = "0"
            elif fault == "sku":
                q["id"] += 1
            elif fault == "hook":
                q["events"][3]["raw"]["unit"] = 97500
            elif fault == "filter":
                waves["active"]["never"]["items"][0]["trace"] = {}
            elif fault == "pending":
                q["pending"]["start"] = ["123", 10]
            elif fault == "index":
                waves["moved_end"]["inverse"]["before"]["index"] = 111000
            with self.subTest(fault=fault), self.assertRaises(Invalid):
                lab.grade(bad)


class CrossDuringCart(unittest.TestCase):
    def test_same_response_has_two_prices_with_no_edit(self):
        data = read(edge.REPORT)
        report = edge.grade(data)
        self.assertEqual(report["crossed_different"], 4)
        self.assertEqual(report["controls_agree"], 8)
        for case in data["cases"]:
            for stage, display, total in (
                ("open", 97500, 113500),
                ("close", 111000, 100000),
            ):
                result = lab.endpoints(case["rows"][stage]["cross"])
                self.assertEqual(result["cart"]["display"], display)
                self.assertEqual(result["public"]["unit"], display)
                self.assertEqual(result["cart"]["total"], total)
        data["cases"][0]["rows"]["close"]["cross"]["items"][0]["data"]["display"] = (
            97500
        )
        with self.assertRaises(Invalid):
            edge.grade(data)


if __name__ == "__main__":
    unittest.main()
