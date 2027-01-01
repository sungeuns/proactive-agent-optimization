"""Recheck the paired guest sessions against their independent fresh-cart controls."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_firstinbox_store as study


class FirstInboxStoreTests(unittest.TestCase):
    def setUp(self):
        self.stores = json.loads(study.RAW.read_bytes())
        self.shop = self.stores[0]
        self.frames = self.shop["frames"]

    def test_reject_tampered_measurement(self):
        for key in study.PINS:
            with (
                self.subTest(key=key),
                patch.dict(study.PINS, {key: "0" * 64}),
                self.assertRaises(ValueError),
            ):
                study.frozen()

    def test_stale_public_fields_must_trigger_recheck(self):
        steady = self.frames[0]["public"]
        for name in ("sha256", "modified"):
            edited = steady | {name: "changed"}
            for method in ("products", "settings", "active", "split", "schedule"):
                with self.subTest(name=name, method=method):
                    self.assertTrue(study.changed(steady, edited, 0, method))

    def test_real_time_boundary(self):
        early = self.frames[4]["after"]
        late = self.frames[5]["public"]
        self.assertEqual(early["terms"], late["terms"])
        self.assertLessEqual(early["at"], early["terms"][-1])
        self.assertLess(late["terms"][-1], late["at"])
        self.assertEqual(early["markers"][0], late["markers"][0])
        self.assertNotEqual(early["markers"][1], late["markers"][1])
        self.assertFalse(study.changed(early, late, 5, "split"))
        self.assertTrue(study.changed(early, late, 15, "split"))
        self.assertEqual(study.applied(early, 19), (3000, 5000))
        self.assertEqual(study.applied(late, 19), (0, 0))

    def test_bad_order_rows_quotes_or_markers_are_detected(self):
        for edit in (
            "clock",
            "marker",
            "order",
            "price",
            "shipping",
            "status",
            "cart",
            "window",
        ):
            shop = deepcopy(self.shop)
            frame = shop["frames"][5]
            match edit:
                case "clock":
                    frame["public"]["at"] = frame["public"]["terms"][-1]
                case "marker":
                    frame["public"]["markers"][1] = "stale"
                case "order":
                    frame["fresh"].reverse()
                case "price":
                    frame["public"]["prices"][9] += 1
                case "shipping":
                    frame["fresh"][9][-1][0][2:4] = [5000, 105000]
                case "status":
                    frame["fresh"][19][3][-2] = 200
                case "cart":
                    frame["return"].pop()
                case "window":
                    frame["after"]["end"] += 1
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                study.validate(shop, "UTC")

    def test_expiration_cannot_be_read_from_a_settings_digest(self):
        for cart in self.frames[5]["return"][10:]:
            self.assertEqual(cart[3], [200, 200])
            self.assertEqual(cart[-1][0][-1], ["woocommerce_rest_cart_coupon_error"])
            self.assertFalse(cart[-1][1][-1])
        self.assertEqual(study.quote(self.frames[4]["fresh"][19]), 102000)
        self.assertEqual(study.quote(self.frames[5]["fresh"][19]), 100000)
        settings = study.evaluate(self.shop, 5, "settings")
        self.assertEqual((settings["stale_reused"], settings["missed"]), (10, 1))
        loose = study.evaluate(self.shop, 5, "settings", offset=2000)
        self.assertEqual((loose["wrong_amount"], loose["over_budget"]), (10, 9))

    def test_dispatches_and_right_amounts(self):
        report = study.frozen()
        observed = report["observed"]
        self.assertEqual((observed["cart_calls"], observed["products_get"]), (1480, 32))
        self.assertEqual((observed["first_errors"], observed["final_errors"]), (20, 0))
        for method, requests, correct, wrong in (
            ("cart_only", 300, 102, 0),
            ("prior_due", 94, 74, 0),
            ("products", 14, 74, 20),
            ("settings", 174, 100, 0),
            ("active", 234, 102, 0),
            ("split", 214, 102, 0),
            ("schedule", 118, 102, 0),
            ("schedule_due", 44, 102, 0),
        ):
            row = report["existing"][method]
            with self.subTest(method=method):
                self.assertEqual(
                    (row["requests"], row["correct"], row["wrong_amount"]),
                    (requests, correct, wrong),
                )
                self.assertEqual(
                    (row["opportunities"], row["newly_eligible"]), (102, 28)
                )
                self.assertEqual(row["requests"], row["public"] + row["cart_calls"])
                self.assertEqual(row["correct"] + row["missed"], row["opportunities"])
                self.assertEqual(row["correct"], report["rebuilt"][method]["correct"])
        self.assertEqual(report["existing"]["products"]["stale_reused"], 84)
        self.assertEqual(report["rebuilt"]["cart_only"]["requests"], 1040)

    def test_charge_for_http_200_error_retry_before_showing(self):
        one = study.evaluate(self.shop, 5, "schedule_due", cap=1)
        two = study.evaluate(self.shop, 5, "schedule_due", cap=2)
        self.assertEqual((one["cart_calls"], two["cart_calls"]), (1, 2))
        self.assertEqual((one["new_correct"], two["new_correct"]), (0, 1))

    def test_same_per_return_budget_includes_public_request(self):
        for method, expected in (
            ("cart_only", 29),
            ("prior_due", 55),
            ("schedule", 95),
            ("schedule_due", 96),
        ):
            total = 0
            for shop in self.stores:
                for step in range(1, 8):
                    cap = 6 if method in ("cart_only", "prior_due") else 5
                    row = study.evaluate(shop, step, method, cap=cap)
                    self.assertLessEqual(row["requests"], 6)
                    total += row["correct"]
            self.assertEqual(total, expected)

    def test_actual_retained_tokens_cost_more_than_independent_returns(self):
        report = study.frozen()
        chain = report["chain"]
        got = chain["observed"]
        self.assertEqual((got["opened"], got["retries"], got["requests"]), (28, 10, 52))
        self.assertEqual((got["correct"], got["wrong_amount"]), (102, 0))
        self.assertEqual(
            got["requests"] - report["existing"]["schedule_due"]["requests"], 8
        )
        self.assertEqual(
            chain["cart_gets_by_step"],
            {"lower_threshold": 10, "expiry": 4, "restore_threshold": 24},
        )

    def test_actual_selective_chain_rejects_missing_or_extra_cart(self):
        stores = json.loads(study.CHAIN.read_bytes())
        for phase, index in ((1, 0), (5, 19)):
            bad = deepcopy(stores)
            frame = bad[0]["frames"][phase]
            if phase == 1:
                frame["return"][index] = [
                    0,
                    frame["public"]["at"],
                    frame["public"]["at"],
                    [200],
                    1,
                    [study.truth(1, 0)],
                ]
            else:
                frame["return"][index] = None
            with self.subTest(phase=phase), self.assertRaises(ValueError):
                study.chain(bad)


if __name__ == "__main__":
    unittest.main()
