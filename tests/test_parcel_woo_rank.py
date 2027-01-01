"""No live shop access. Recompute all 57 native carts from recorded observations."""

import unittest
from copy import deepcopy

from optional import parcel_woo_rank as r


class NativeClasses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipts = r.load()
        cls.steps = cls.receipts["steps"]
        cls.result = r.verify(cls.receipts)

    def test_public_body_cannot_choose(self):
        cases = [
            self.steps[k]
            for k in (
                "initial",
                "flip_class_charge",
                "unassigned_only",
                "nobody_by_one",
            )
        ]
        self.assertEqual(len({s["public"]["digest"] for s in cases}), 1)
        self.assertEqual(
            [r.first([x["total"] for x in row["carts"]]) for row in cases],
            [1, 0, 2, None],
        )
        self.assertEqual([s["change"]["delta"] for s in cases[1:]], [["flat"]] * 3)

    def test_lower_price_higher_checkout(self):
        free = self.steps["equal_threshold"]["carts"][0]
        paid = self.steps["one_less"]["carts"][0]
        self.assertEqual(free["unit"] - paid["unit"], 1)
        self.assertEqual(paid["total"] - free["total"], 3999)
        self.assertEqual(self.steps["raise_minimum"]["change"]["delta"], ["free"])

    def test_manager_can_extract_five_types_but_not_guest(self):
        initial = self.steps["initial"]
        self.assertEqual(len(initial["metrics"]), 5)
        for key in initial["metrics"]:
            self.assertEqual(initial["metrics"][key]["status"], 200)
            self.assertEqual(
                self.receipts["guest"][key], [401, "woocommerce_rest_cannot_view"]
            )
        self.assertLess(
            initial["metrics"]["methods"]["bytes"],
            self.receipts["full_methods"]["bytes"],
        )

    def test_shipping_class_and_product_identity(self):
        step = self.steps["initial"]
        for key, val in [
            ("sku", "OTHER"),
            ("price", "97499"),
            ("tax_status", "taxable"),
            ("virtual", True),
            ("shipping_class_id", 0),
            ("shipping_class_id", True),
            ("shipping_class_id", 9999),
        ]:
            data = deepcopy(step["settings"])
            data["products"][0][key] = val
            with self.subTest(key=key, value=val):
                self.assertIsNone(r.estimate(step["public"]["products"], data))
        data = deepcopy(step["settings"])
        data["products"].reverse()
        self.assertEqual(
            r.estimate(step["public"]["products"], data), [4000, 2500, 1000]
        )

    def test_flat_cost_and_formula_rejected(self):
        step = self.steps["initial"]
        for val in [
            "",
            None,
            True,
            "1.0",
            "01500",
            "-1",
            "1500 * [qty]",
            "１",
            "1" * 13,
        ]:
            data = deepcopy(step["settings"])
            data["methods"][0]["settings"]["cost"]["value"] = val
            with self.subTest(value=val):
                self.assertIsNone(r.estimate(step["public"]["products"], data))

    def test_free_not_selected_and_absent_rate_is_not_free(self):
        also = self.steps["also_show_paid"]["carts"][0]
        self.assertEqual(
            also["rates"], [["flat_rate", 4000, True], ["free_shipping", 0, False]]
        )
        blank = self.steps["blank_rate"]["carts"][2]
        self.assertEqual(
            [blank[k] for k in ("calculated", "rates", "shown", "total")],
            [True, [], 97500, None],
        )

    def test_two_postal_regions(self):
        a = self.steps["postal_main"]
        b = self.steps["postal_other"]
        self.assertEqual(a["public"]["digest"], b["public"]["digest"])
        self.assertEqual(a["settings"], b["settings"])
        self.assertNotEqual(a["carts"][1]["total"], b["carts"][1]["total"])
        self.assertIsNone(r.estimate(a["public"]["products"], a["settings"]))

    def test_selector_and_costs(self):
        scores = self.result["scores"]
        self.assertEqual(self.result["eligible"], 13)
        self.assertEqual(len(self.result["held"]), 6)
        self.assertEqual(scores["unit_only"]["correct_top"], 4)
        self.assertEqual(scores["oracle_shared_floor"]["correct_top"], 4)
        self.assertEqual(scores["first_shipping"]["correct_top"], 6)
        self.assertEqual(scores["class_and_minimum"]["correct_top"], 11)
        self.assertEqual(scores["class_and_minimum"]["correct_none"], 2)
        self.assertEqual(scores["class_and_minimum"]["cart_cost"]["requests"], 33)
        self.assertEqual(scores["sequential"]["cart_cost"]["requests"], 75)
        self.assertEqual(scores["sequential"]["above_cap"], 14)
        self.assertLess(
            self.result["local_merchant"]["sql"], self.result["merchant_api"]["sql"]
        )

    def test_tamper_in_cart_or_merchant_inputs_fails(self):
        for path in [
            ("carts", 0, "total"),
            ("local", "settings", "methods", 0, "settings", "cost", "value"),
        ]:
            data = deepcopy(self.receipts)
            target = data["steps"]["initial"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = "2501"
            with self.subTest(path=path), self.assertRaises(ValueError):
                r.verify(data)
