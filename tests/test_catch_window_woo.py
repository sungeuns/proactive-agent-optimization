"""Check the recorded export and independently count stale views and merchant changes."""

import copy
import json
import unittest

from optional import catch_window_woo as lab


class Merchant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.FILE.read_bytes())

    def test_read_provenance(self):
        self.assertEqual(lab.verify(self.doc), self.doc["summary"])
        self.assertEqual(self.doc["before"]["orders"], 0)
        self.assertEqual(self.doc["after"], self.doc["before"])

    def test_only_consented_fields(self):
        for key, numbers in (
            ("initial", [1, 2, 3, 4, 5, 6]),
            ("revised", [1, 2, 4, 5, 6]),
        ):
            rows = self.doc[key]
            self.assertEqual([r["sku"] for r in rows], [f"WX-{n}" for n in numbers])
            for row in rows:
                self.assertEqual(set(row), {"sku", "start_ms", "end_ms"})
                self.assertEqual(row["end_ms"] - row["start_ms"], 14000)
        self.assertEqual(
            self.doc["revised"][-1]["start_ms"] - self.doc["initial"][-1]["start_ms"],
            3000,
        )

    def test_boundary(self):
        item = self.doc["initial"][0]
        self.assertEqual(lab.active([item], item["start_ms"] - 1), set())
        self.assertEqual(lab.active([item], item["start_ms"]), {item["sku"]})
        self.assertEqual(lab.active([item], item["end_ms"] - 1), {item["sku"]})
        self.assertEqual(lab.active([item], item["end_ms"]), set())

    def test_cart_truth(self):
        waves = self.doc["rows"]
        records = [self.doc["first"]] + [
            wave[k] for wave in waves for k in ("before", "after")
        ]
        carts = [bill for row in records for bill in row["carts"]]
        self.assertEqual(len(carts), 66)
        self.assertEqual(sum(x["stored"] != x["total"] - x["fee"] for x in carts), 10)
        self.assertEqual(sum(x["unit"] != x["total"] - x["fee"] for x in carts), 0)
        self.assertEqual(sum(x["on_sale"] for x in carts), 14)
        self.assertTrue(all(x["total"] == 124000 for x in carts if x["sku"] == "WX-3"))
        self.assertEqual(waves[2]["after"]["carts"][-1]["total"], 124000)
        self.assertEqual(waves[3]["before"]["carts"][-1]["total"], 94000)

    def test_reject_tampering(self):
        for path, value in (
            (("initial", 0, "price"), 1),
            (("revised", 1, "sku"), "WX-7"),
            (("initial", 0, "end_ms"), False),
            (("guest", 0), False),
            (("held",), False),
            (("denials", "password"), False),
            (("first", "carts", 0, "total"), 99000),
            (("rows", 0, "jobs", 0, "edge"), "end"),
            (("rows", 0, "jobs", 0, "at"), 0),
            (("rows", 0, "before", "carts", 0, "stored"), 95000),
            (("rows", 1, "after", "prices", 0, "on_sale"), True),
            (("rows", 2, "after", "carts", 5, "total"), 94000),
            (("rows", 3, "before", "start"), self.doc["t"]),
            (("rows", 4, "jobs"), []),
            (("after", "orders"), 1),
            (("sources", "helper"), "stale"),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                modified = copy.deepcopy(self.doc)
                row = modified
                for key in path[:-1]:
                    row = row[key]
                row[path[-1]] = value
                lab.verify(modified)
