import json
import unittest

from optional import unsignalled_woo as lab
from tools.sale_times import Invalid


class RealCarts(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.steps = self.data["phases"]

    def test_pairing(self):
        lab.grade(self.data)
        self.assertEqual(sum(len(s["checks"]) for s in self.steps.values()), 45)
        for stage, reference in (("reprice", "shipping"), ("close", "before")):
            self.assertEqual(
                self.steps[stage]["checks"], self.steps[reference]["checks"]
            )

    def test_wrong_quote(self):
        self.steps["fee"]["checks"]["11"]["three_step"]["fee"] = 0
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_missing_product(self):
        del self.steps["shipping"]["checks"]["11"]
        with self.assertRaises(Invalid):
            lab.grade(self.data)

    def test_hidden_flips(self):
        for a, b, falls in (
            ("sale", "shipping", True),
            ("shipping", "fee", False),
            ("sale_again", "shipping_again", True),
        ):
            old, new = self.steps[a], self.steps[b]
            self.assertEqual(old["public_sha256"], new["public_sha256"])
            self.assertEqual(old["csv_sha256"], new["csv_sha256"])
            flips = []
            for key in lab.IDS:
                first = old["checks"][key]["explicit"]["total"]
                second = new["checks"][key]["explicit"]["total"]
                self.assertNotEqual(first, second)
                if (first <= 100000) != (second <= 100000):
                    flips.append(key)
                    self.assertEqual(second <= 100000, falls)
            self.assertEqual(flips, ["11", "13"])

    def test_only_summary_fields_saved(self):
        for part in self.steps.values():
            self.assertEqual(
                set(part),
                {"checks", "start_ms", "end_ms", "csv_sha256", "public_sha256"},
            )
            for row in part["checks"].values():
                self.assertEqual(
                    set(row),
                    {"status", "detail_equal", "explicit", "three_step", "price"},
                )
                for key in ("explicit", "three_step"):
                    self.assertEqual(
                        set(row[key]), {"sku", "unit", "shipping", "fee", "total"}
                    )
