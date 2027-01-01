"""Regression checks for the two guest checkout evidence paths, offline."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern.desk import POLICY, START, sample, snapshot
from tools.lantern_desk import decide

ROUTES = ("cart", "proof")
RECHECK = ("recheck", None)


class GuestCheckout(unittest.TestCase):
    def test_boundary_and_reduced_discount_on_both_paths(self):
        for route in ROUTES:
            for limit, expected in ((0, ("within", 297700)), (2, ("over", 302700))):
                with self.subTest(route=route, limit=limit):
                    inputs = sample(route, limit)
                    before = deepcopy(inputs)
                    result = decide(**inputs)
                    self.assertEqual(result, expected)
                    self.assertIs(type(result[1]), int)
                    self.assertEqual(inputs, before)

    def test_permission_before_payload_and_guest_identity(self):
        for route in ROUTES:
            for flag in (False, None, 1):
                with self.subTest(route=route, flag=flag):
                    denied = dict(sample(route), permitted=flag, cart=None)
                    self.assertEqual(decide(**denied), ("withdrawn", None))
                    other = dict(sample(route), same_guest=flag)
                    self.assertEqual(decide(**other), RECHECK)

    def test_neither_or_both_evidence_paths(self):
        for inputs in (
            dict(sample("cart"), earlier=None),
            dict(sample("cart"), request="R00001"),
            dict(sample("proof"), proof=None),
            dict(sample("proof"), request=None),
            dict(sample("proof"), earlier=snapshot(0)),
        ):
            self.assertEqual(decide(**inputs), RECHECK)

    def test_cart_and_checkout_disagree_after_discount_change(self):
        for before, after in ((0, 2), (2, 0)):
            inputs = dict(sample("cart", after), earlier=snapshot(before))
            self.assertEqual(decide(**inputs), RECHECK)

    def test_cart_auto_reduced_to_two_units_is_cheaper_but_wrong(self):
        for route in ROUTES:
            inputs = sample(route, short=True)
            self.assertEqual(inputs["cart"]["totals"]["total_price"], "198500")
            self.assertEqual(inputs["cart"]["items_count"], 2)
            self.assertEqual(decide(**inputs), RECHECK)

    def test_proof_must_match_this_request_and_time_window(self):
        for field, value in (
            ("mode", "guest-total-v2"),
            ("request", "R00002"),
            ("stamp", START - 1),
            ("stamp", START + 41),
            ("stamp", float(START)),
        ):
            with self.subTest(field=field, value=value):
                inputs = sample("proof")
                inputs["proof"][field] = value
                self.assertEqual(decide(**inputs), RECHECK)

    def test_inclusive_two_second_limit_and_six_hundred_ms_margin(self):
        for route in ROUTES:
            for elapsed, expected in ((2000, ("within", 297700)), (2001, RECHECK)):
                with self.subTest(route=route, elapsed=elapsed):
                    inputs = dict(sample(route), now=START + elapsed)
                    self.assertEqual(decide(**inputs), expected)
            for remaining, expected in ((600, ("within", 297700)), (599, RECHECK)):
                with self.subTest(route=route, remaining=remaining):
                    now = POLICY.end * 1000 - remaining
                    inputs = dict(
                        sample(route), start=now - 100, finish=now - 10, now=now
                    )
                    if route == "proof":
                        inputs["proof"]["stamp"] = now - 50
                    self.assertEqual(decide(**inputs), expected)

    def test_expired_or_unordered_clock(self):
        for route in ROUTES:
            for field, value in (
                ("start", START + 41),
                ("finish", START + 51),
                ("now", START + 39),
                ("now", POLICY.end * 1000),
                ("now", True),
            ):
                with self.subTest(route=route, field=field):
                    inputs = sample(route)
                    inputs[field] = value
                    self.assertEqual(decide(**inputs), RECHECK)

    def test_existing_order_or_payment_is_out_of_scope(self):
        for index, value in enumerate((9, "pending", "other", "9", {})):
            with self.subTest(index=index):
                inputs = sample("proof")
                inputs["preview"][index] = value
                self.assertEqual(decide(**inputs), RECHECK)

    def test_order_id_zero_must_be_an_integer(self):
        for invalid in (False, 0.0, "0"):
            inputs = sample("cart")
            inputs["preview"][0] = invalid
            self.assertEqual(decide(**inputs), RECHECK)

    def test_reported_low_stock_must_cover_the_exact_line_quantity(self):
        for route in ROUTES:
            for left, expected in (
                (2, ("within", 297700)),
                (1, RECHECK),
                (0, RECHECK),
                ("2", RECHECK),
                (2.0, RECHECK),
            ):
                with self.subTest(route=route, left=left):
                    inputs = sample(route)
                    inputs["cart"]["items"][0]["low_stock_remaining"] = left
                    self.assertEqual(decide(**inputs), expected)
        inputs = sample("cart")
        inputs["earlier"]["items"][1]["low_stock_remaining"] = True
        self.assertEqual(decide(**inputs), RECHECK)

    def test_matching_stale_responses_do_not_prove_live_coupon_availability(self):
        inputs = sample("cart")
        # The simulated seller changes the cap between reads. The checkout
        # still echoes the old amount. Neither response reveals that change.
        after_change = snapshot(2)
        self.assertEqual(decide(**inputs), ("within", 297700))
        self.assertEqual(after_change["totals"]["total_price"], "302700")

    def test_invalid_or_out_of_stock_even_if_two_totals_match(self):
        for route in ROUTES:
            for field, value in (
                ("quantity", 1),
                ("sku", "TEA-54"),
                ("backorders_allowed", True),
                ("quantity_limits", None),
                (
                    "quantity_limits",
                    {"minimum": 1, "maximum": 1, "multiple_of": 1, "editable": True},
                ),
            ):
                with self.subTest(route=route, field=field, value=value):
                    inputs = sample(route)
                    for cart in (inputs["cart"], inputs["earlier"]):
                        if cart is not None:
                            cart["items"][0][field] = value
                    self.assertEqual(decide(**inputs), RECHECK)

    def test_bad_evidence_in_either_response(self):
        for side in ("cart", "earlier"):
            for field in ("coupon", "total", "shipping", "errors"):
                with self.subTest(side=side, field=field):
                    inputs = sample("cart")
                    body = inputs[side]
                    if field == "coupon":
                        body["coupons"][0]["code"] = "other"
                    elif field == "total":
                        body["totals"]["total_price"] = "297699"
                    elif field == "shipping":
                        body["shipping_address"]["postcode"] = "10000"
                    else:
                        body["errors"].append({"code": "out_of_stock"})
                    self.assertEqual(decide(**inputs), RECHECK)


if __name__ == "__main__":
    unittest.main()
