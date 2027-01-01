"""Offline checks of the two successive cart bodies in a Tide guest batch."""

import sys
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.lantern_cart import INVALID, MAX, Watch, delivered
from tools.lantern_tide_pair import amounts, pair

WATCH = Watch(
    68, "TEA-51", "tide0012", "KR", "", "04524", 94200, 1800000000, 1800000012
)


def cart(w, price, discount, fee):
    """Independent synthetic response. Zero discount denotes the add-item step."""
    krw = {"currency_code": "KRW", "currency_minor_unit": 0}
    address = {"country": w.country, "state": w.region, "postcode": w.postcode}
    key = f"line-{w.item}"
    item = {
        "id": w.item,
        "sku": w.sku,
        "key": key,
        "quantity": 1,
        "type": "simple",
        "variation": [],
        "parent_item_key": None,
        "backorders_allowed": False,
        "show_backorder_badge": False,
        "prices": {**krw, "price": str(price), "regular_price": str(price)},
        "totals": {
            **krw,
            "line_subtotal": str(price),
            "line_total": str(price - discount),
            "line_total_tax": "0",
            "line_subtotal_tax": "0",
        },
    }
    coupon = {
        "code": w.coupon,
        "discount_type": "fixed_cart",
        "totals": {**krw, "total_discount": str(discount), "total_discount_tax": "0"},
    }
    package = {
        "destination": address.copy(),
        "items": [{"quantity": 1, "key": key}],
        "shipping_rates": [
            {
                **krw,
                "selected": True,
                "taxes": "0",
                "price": str(fee),
                "method_id": "flat_rate" if fee else "free_shipping",
            }
        ],
    }
    return {
        "errors": [],
        "fees": [],
        "coupons": [coupon] if discount else [],
        "items": [item],
        "items_count": 1,
        "needs_shipping": True,
        "has_calculated_shipping": True,
        "shipping_address": address,
        "shipping_rates": [package],
        "totals": {
            **krw,
            "total_items": str(price),
            "total_shipping": str(fee),
            "total_discount": str(discount),
            "total_price": str(price - discount + fee),
            "total_items_tax": "0",
            "total_tax": "0",
            "total_shipping_tax": "0",
            "total_fees": "0",
            "total_fees_tax": "0",
            "total_discount_tax": "0",
            "tax_lines": [],
        },
    }


class TidePair(unittest.TestCase):
    def setUp(self):
        self.before = cart(WATCH, 104200, 0, 0)
        self.after = cart(WATCH, 104200, 10000, 0)

    def test_same_cart_before_and_after_no_mutation(self):
        original = deepcopy((self.before, self.after))
        prior = amounts(WATCH, self.before)
        self.assertEqual(prior, [104200, 0, 0, 104200])
        self.assertEqual(
            pair(WATCH, self.before, self.after), (prior, [104200, 10000, 0, 94200])
        )
        self.assertEqual((self.before, self.after), original)
        prior[0] = 1
        self.assertEqual(amounts(WATCH, self.before), [104200, 0, 0, 104200])

    def test_shipping_can_erase_or_reverse_savings(self):
        for price, first, second, total in (
            (104200, 0, 15000, 109200),
            (110000, 0, 0, 100000),
            (109999, 0, 15000, 114999),
            (99999, 15000, 15000, 104999),
            (104200, 0, 10000, 104200),
        ):
            with self.subTest(price=price, fees=(first, second)):
                old = cart(WATCH, price, 0, first)
                new = cart(WATCH, price, 10000, second)
                self.assertEqual(
                    pair(WATCH, old, new),
                    ([price, 0, first, price + first], [price, 10000, second, total]),
                )

    def test_japan_postal_formats_but_no_destination_change(self):
        jp = replace(WATCH, country="JP", region="JP13", postcode="1000001")
        old = cart(jp, 104200, 0, 0)
        new = cart(jp, 104200, 10000, 15000)
        old["shipping_address"]["postcode"] = "100-0001"
        new["shipping_rates"][0]["destination"]["postcode"] = "100-0001"
        self.assertEqual(pair(jp, old, new)[1][-1], 109200)
        with self.assertRaises(INVALID):
            pair(jp, old, self.after)
        new["shipping_address"]["city"] = "other"
        new["shipping_rates"][0]["destination"]["city"] = "other"
        with self.assertRaises(INVALID):
            pair(jp, old, new)

    def test_identifiers_and_prices_must_survive_both_steps(self):
        alternate = cart(WATCH, 110001, 10000, 0)
        other = deepcopy(self.after)
        other["items"][0]["key"] = "changed"
        other["shipping_rates"][0]["items"][0]["key"] = "changed"
        for snapshot in (alternate, other):
            self.assertGreater(delivered(WATCH, snapshot), 0)
            with self.assertRaises(INVALID):
                pair(WATCH, self.before, snapshot)

    def test_no_coupon_means_no_discount_and_no_coupon_row(self):
        with self.assertRaises(INVALID):
            amounts(WATCH, self.after)
        credited = deepcopy(self.after)
        credited["coupons"] = []
        with self.assertRaises(INVALID):
            amounts(WATCH, credited)
        self.before["coupons"] = self.after["coupons"]
        with self.assertRaises(INVALID):
            amounts(WATCH, self.before)

    def test_reject_wrong_missing_or_duplicate_fixed_coupon(self):
        for changes in (
            {"code": "other"},
            {"discount_type": "percent"},
            {
                "totals": {
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                    "total_discount": "10001",
                    "total_discount_tax": "0",
                }
            },
        ):
            bad = deepcopy(self.after)
            bad["coupons"][0].update(changes)
            with self.assertRaises(INVALID):
                pair(WATCH, self.before, bad)
        for coupons in ([], self.after["coupons"] * 2, None):
            with self.assertRaises(INVALID):
                pair(WATCH, self.before, dict(self.after, coupons=coupons))
        with self.assertRaises(INVALID):
            pair(WATCH, self.before, self.before)

    def test_both_steps_reject_bad_line_rate_or_arithmetic(self):
        changes = {
            "errors": [{"code": "missing"}],
            "fees": [{}],
            "items_count": True,
            "needs_shipping": 1,
            "has_calculated_shipping": False,
            "items.0.id": 68.0,
            "items.0.sku": "TEA-52",
            "items.0.type": "variation",
            "items.0.quantity": True,
            "items.0.backorders_allowed": 0,
            "items.0.show_backorder_badge": True,
            "items.0.is_virtual": True,
            "items.0.variation": [{}],
            "items.0.parent_item_key": "extra",
            "items.0.prices.price": "104201",
            "items.0.prices.regular_price": "104201",
            "items.0.prices.currency_code": "JPY",
            "items.0.totals.line_total": "94201",
            "items.0.totals.line_subtotal": "104199",
            "items.0.totals.line_total_tax": "1",
            "items.0.totals.line_subtotal_tax": 0,
            "items.0.totals.currency_minor_unit": False,
            "shipping_address.postcode": "04525",
            "shipping_rates.0.destination.country": "JP",
            "shipping_rates.0.items.0.key": "unbound",
            "shipping_rates.0.items.0.quantity": 1.0,
            "shipping_rates.0.shipping_rates.0.selected": 1,
            "shipping_rates.0.shipping_rates.0.price": "1",
            "shipping_rates.0.shipping_rates.0.taxes": "1",
            "shipping_rates.0.shipping_rates.0.currency_code": "USD",
            "shipping_rates.0.shipping_rates.0.method_id": "local_pickup",
            "totals.currency_minor_unit": 2,
            "totals.total_items": "0104200",
            "totals.total_shipping": str(MAX + 1),
            "totals.total_price": "1000",
            "totals.total_discount": "-1",
            "totals.total_tax": "1",
            "totals.total_shipping_tax": 0,
            "totals.total_items_tax": "0.0",
            "totals.total_fees": "1",
            "totals.total_fees_tax": "1",
            "totals.total_discount_tax": "1",
            "totals.tax_lines": [{}],
        }
        for index in (0, 1):
            for path, value in changes.items():
                with self.subTest(step=index, path=path):
                    bodies = deepcopy([self.before, self.after])
                    obj = bodies[index]
                    *parents, key = path.split(".")
                    for p in parents:
                        obj = obj[int(p) if p.isdigit() else p]
                    obj[key] = value
                    with self.assertRaises(INVALID):
                        pair(WATCH, *bodies)

    def test_reject_additional_even_unselected_methods_and_lines(self):
        for idx in (0, 1):
            for path in (
                ("items",),
                ("shipping_rates",),
                ("shipping_rates", 0, "items"),
                ("shipping_rates", 0, "shipping_rates"),
            ):
                with self.subTest(step=idx, path=path):
                    bodies = deepcopy([self.before, self.after])
                    rows = bodies[idx]
                    for k in path:
                        rows = rows[k]
                    rows.append(dict(rows[0], selected=False))
                    with self.assertRaises(INVALID):
                        pair(WATCH, *bodies)

    def test_incomplete_or_invalid_watch_and_evidence(self):
        for w in (
            None,
            replace(WATCH, ceiling=True),
            replace(WATCH, item=0),
            replace(WATCH, coupon="UPPER"),
        ):
            with self.assertRaises(INVALID):
                amounts(w, self.before)
        for idx, body in enumerate((self.before, self.after)):
            for key in body:
                with self.subTest(step=idx, missing=key):
                    bodies = deepcopy([self.before, self.after])
                    del bodies[idx][key]
                    with self.assertRaises(INVALID):
                        pair(WATCH, *bodies)


if __name__ == "__main__":
    unittest.main()
