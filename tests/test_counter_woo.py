import json
import unittest

from optional import counter_woo as lab
from tools.sale_times import Invalid


class CounterWoo(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.steps = self.data["phases"]

    def test_native_replay(self):
        result = lab.analyze(self.data)
        self.assertEqual(result["counts"]["drops"], 11)
        self.assertEqual(result["counts"]["pages"], 90)
        for mode, checks, timely in (
            ("raw", 90, 11),
            ("masked", 30, 7),
            ("text", 30, 7),
            ("prices", 25, 6),
        ):
            actual = result["signals"][mode]
            self.assertEqual((actual["checks"], actual["timely"]), (checks, timely))
            self.assertEqual(actual.get("late", 0), 0)

    def test_quantity_is_dynamic(self):
        for s in lab.STEPS:
            for k in lab.IDS:
                a, b = self.steps[s][k]["pages"]
                self.assertNotEqual(a["raw"], b["raw"])
                self.assertEqual(a["masked"], b["masked"])
                self.assertEqual(a["quantity_ids"], 2)
                self.assertEqual(a["nonce_literals"], 0)
                self.assertEqual(a["extra_text"], 0)

    def test_fee_and_shipping(self):
        for old, new in (
            ("sale", "shipping"),
            ("shipping", "fee"),
            ("sale_again", "shipping_again"),
        ):
            for key in lab.IDS:
                a, b = self.steps[old][key], self.steps[new][key]
                self.assertEqual(a["pages"][0]["text"], b["pages"][0]["text"])
                self.assertEqual(a["pages"][0]["masked"], b["pages"][0]["masked"])
                self.assertNotEqual(a["cart"]["total"], b["cart"]["total"])
        self.assertEqual(
            [self.steps[x]["cart"]["total"] for x in ("packing:on", "packing:off")],
            [102200, 100000],
        )

    def test_other_products(self):
        a, b = [self.steps[s]["13"]["pages"][0] for s in ("close", "reprice")]
        self.assertEqual(a["prices"], b["prices"])
        self.assertNotEqual(a["other_prices"], b["other_prices"])
        self.assertNotEqual(a["text"], b["text"])

    def test_reject_different_sku_or_price(self):
        page = self.steps["sale"]["11"]["pages"][0]
        page["sku"] = "LEAD-X"
        with self.assertRaises(Invalid):
            lab.analyze(self.data)
        page["sku"] = "LEAD-B"
        page["prices"][-1] += 1
        with self.assertRaises(Invalid):
            lab.analyze(self.data)
