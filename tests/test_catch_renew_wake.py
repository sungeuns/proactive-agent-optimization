"""A content- and clock-aware check of the stopped-worker experiment."""

import copy
import json
import unittest
from unittest.mock import patch

from optional import catch_renew_wake as lab


class ReceiptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.primary, cls.renamed = [
            json.loads((lab.DATA / f"catch-renew-{name}.json").read_bytes())
            for name in ("wake", "relabel")
        ]
        cls.results = lab.verify()

    def test_store_evidence(self):
        for key, run in self.results.items():
            by = run["by_arm"]
            for mode in ["current", "witness"]:
                for cap in (1, 5):
                    self.assertEqual(by[f"{mode}_{cap}"], by[f"{mode}_ld_{cap}"])
            self.assertEqual(
                by["witness_5"],
                {"hit": 20, "outside": 0, "all": 4, "on_time": 4, "checks": 20},
            )
            self.assertEqual(
                by["current_5"],
                {"hit": 12, "outside": 8, "all": 0, "on_time": 4, "checks": 20},
            )
            self.assertEqual(
                by["start_5"], by["current_5" if key == "relabel" else "witness_5"]
            )
            self.assertEqual(run["controls"], 16)
            self.assertGreater(run["min_margin_ms"], 0)
            self.assertEqual(run["orders"], 0)

    def test_independent_truth_from_observed_values(self):
        for doc in (self.primary, self.renamed):
            counts = [[0, 0] for _ in range(10)]
            for b in doc["runs"]:
                real = {s for s, unit, *_ in b["observed"] if unit == 120000}
                self.assertEqual(len(real), 5)
                for j in range(10):
                    row = next(z for z in b["runs"] if z["id"] == j)
                    body = row["active"][0][1]
                    for part in body.split(" · "):
                        name, value = part.split()
                        self.assertEqual(
                            int(value[:-1]), 99000 - 100 * (int(name[-3:]) - 101)
                        )
                        counts[j][int(name not in real)] += 1
            a, b = [2, 2], [12, 8]
            e, f = [4, 0], [20, 0]
            self.assertEqual(
                counts,
                [a, b, a, b, e, f, e, f] + ([a, b] if doc is self.renamed else [e, f]),
            )

    def test_stale_receipt_is_not_credited(self):
        b = self.primary["runs"][0]
        row = copy.deepcopy(b["runs"][1])
        end = b["current"][0][4]
        self.assertTrue(lab.on_time(row, end))
        self.assertFalse(lab.on_time(row, row["checked"]))
        row["checked"] = min(k[2] for k in row["checks"])
        self.assertLess(row["checked"], end)
        self.assertFalse(lab.on_time(row, end))
        row["checked"] -= 1
        self.assertTrue(lab.on_time(row, end))

    def test_changed_evidence_fails(self):
        for key, value in (
            ("windows", 1),
            ("left", 1),
            ("active", []),
            ("checks", []),
            ("calls", []),
            ("sent", 0),
            ("chosen", []),
            ("first", True),
            ("rejected", 1),
            ("offered", [4]),
        ):
            with self.subTest(key=key):
                doc = copy.deepcopy(self.primary)
                doc["runs"][1]["runs"][2][key] = value
                with self.assertRaises(ValueError):
                    lab.validate(doc)

    def test_controls_and_merchant(self):
        for mutation in range(8):
            doc = copy.deepcopy(self.primary)
            b = doc["runs"][1]
            if mutation == 0:
                b["late"][0]["sent"] = b["current"][0][-1] - 1
            if mutation == 1:
                b["runs"][-1]["active"] = [["unknown"]]
            if mutation == 2:
                b["runs"][10]["calls"] = [["WX-101", 200]]
            if mutation == 3:
                b["observed"][2][1] = 94000
            if mutation == 4:
                b["normal"][0][1] = 95000
            if mutation == 5:
                b["enroll"]["status"] = "running"
            if mutation == 6:
                doc["after"] = 1
            if mutation == 7:
                b["runs"][5]["active"][0][1] += "원"
            with self.assertRaises(ValueError):
                lab.validate(doc)

    def test_binding(self):
        with patch.object(lab, "PIN", ""), self.assertRaises(ValueError):
            lab.verify()
        with self.assertRaises(ValueError):
            lab.validate(self.renamed)
        with self.assertRaises(ValueError):
            lab.validate(self.primary, True)
