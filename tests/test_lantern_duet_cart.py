"""Synthetic multi-unit guest responses. No shop, network or cart token."""

import sys
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.lantern_cart import INVALID, MAX, Watch
from tools.lantern_duet_cart import inspect_cart, pair

WATCH = Watch(
    68, "TEA-51", "duet1234", "KR", "", "04524", 310000, 1800000000, 1800000024
)
LINES = ((68, "TEA-51", 1), (69, "TEA-52", 2))


def cart(w, lines, discounts):
    """Build a fresh synthetic snapshot with one total discount per line in KRW."""
    krw = {"currency_code": "KRW", "currency_minor_unit": 0}
    address = {"country": w.country, "state": w.region, "postcode": w.postcode}
    items, parts = [], []
    count = off = 0
    for (pid, sku, n), discount in zip(lines, discounts, strict=True):
        key = f"line-{pid}"
        count += n
        off += discount
        parts.append({"key": key, "quantity": n})
        items.append(
            {
                "id": pid,
                "sku": sku,
                "key": key,
                "quantity": n,
                "type": "simple",
                "variation": [],
                "parent_item_key": None,
                "backorders_allowed": False,
                "show_backorder_badge": False,
                "prices": {**krw, "price": "104200", "regular_price": "104200"},
                "totals": {
                    **krw,
                    "line_subtotal": str(104200 * n),
                    "line_total": str(104200 * n - discount),
                    "line_subtotal_tax": "0",
                    "line_total_tax": "0",
                },
            }
        )
    coupon = {
        "code": w.coupon,
        "discount_type": "fixed_product",
        "totals": {**krw, "total_discount": str(off), "total_discount_tax": "0"},
    }
    package = {
        "destination": address.copy(),
        "items": parts,
        "shipping_rates": [
            {
                **krw,
                "selected": True,
                "price": "0",
                "taxes": "0",
                "method_id": "free_shipping",
                "rate_id": "free_shipping:1",
            }
        ],
    }
    return {
        "errors": [],
        "fees": [],
        "coupons": [coupon] if off else [],
        "items": items,
        "items_count": count,
        "shipping_rates": [package],
        "needs_shipping": True,
        "has_calculated_shipping": True,
        "shipping_address": address,
        "totals": {
            **krw,
            "total_items": str(count * 104200),
            "total_discount": str(off),
            "total_shipping": "0",
            "total_price": str(count * 104200 - off),
            "total_items_tax": "0",
            "total_tax": "0",
            "total_shipping_tax": "0",
            "total_fees": "0",
            "total_fees_tax": "0",
            "total_discount_tax": "0",
            "tax_lines": [],
        },
    }


class DuetCart(unittest.TestCase):
    def setUp(self):
        self.old = cart(WATCH, LINES, (0, 0))
        self.new = cart(WATCH, LINES, (5000, 5000))

    def test_approved_pair_sorted_even_when_store_rows_and_package_differ(self):
        self.old["items"].reverse()
        self.new["shipping_rates"][0]["items"].reverse()
        original = deepcopy((self.old, self.new))
        before, after = pair(WATCH, LINES, self.old, self.new)
        self.assertEqual(
            before,
            {
                "totals": [312600, 0, 0, 312600],
                "lines": [
                    [68, "TEA-51", 1, 104200, 104200, 104200],
                    [69, "TEA-52", 2, 104200, 208400, 208400],
                ],
            },
        )
        self.assertEqual(
            after,
            {
                "totals": [312600, 10000, 0, 302600],
                "lines": [
                    [68, "TEA-51", 1, 104200, 104200, 99200],
                    [69, "TEA-52", 2, 104200, 208400, 203400],
                ],
            },
        )
        self.assertEqual(before, inspect_cart(WATCH, LINES, self.old, applied=False))
        self.assertEqual(after, inspect_cart(WATCH, LINES, self.new, applied=True))
        after["lines"][0][-1] = 0
        self.assertEqual((self.old, self.new), original)

    def test_single_line_and_one_item_without_coupon(self):
        for n in range(1, 5):
            lines = ((68, "TEA-51", n),)
            old = cart(WATCH, lines, (0,))
            values = inspect_cart(WATCH, lines, old, applied=False)
            self.assertEqual(values["totals"], [104200 * n, 0, 0, 104200 * n])
            if n > 1:
                new = cart(WATCH, lines, (5000 * n,))
                self.assertEqual(
                    pair(WATCH, lines, old, new)[1]["totals"][-1], 99200 * n
                )

    def test_realistic_distributions_include_a_zero_discount_line(self):
        for a, b, off in (
            (1, 1, (5000, 5000)),
            (1, 2, (5000, 5000)),
            (2, 1, (10000, 0)),
            (1, 2, (5000, 10000)),
            (2, 1, (10000, 5000)),
            (2, 2, (10000, 10000)),
        ):
            with self.subTest(a=a, b=b, off=off):
                lines = ((68, "TEA-51", a), (69, "TEA-52", b))
                old, new = pair(
                    WATCH, lines, cart(WATCH, lines, (0, 0)), cart(WATCH, lines, off)
                )
                self.assertEqual(old["totals"][-1] - new["totals"][-1], sum(off))
                self.assertEqual(tuple(row[4] - row[5] for row in new["lines"]), off)

    def test_invalid_requests_and_typed_flags(self):
        a, b = LINES
        for lines in (
            None,
            (),
            list(LINES),
            (list(a), b),
            (b, a),
            (a, a),
            (a, b, (70, "TEA-53", 1)),
            (a, (69, a[1], 1)),
            (a, (69, "bad sku", 1)),
            (a, (69, b[1], 4)),
            (a, (69, b[1], 0)),
            (a, (69, b[1], True)),
            (a, (69, b[1], 2.0)),
            ((68.0, a[1], 1), b),
            ((True, a[1], 1), b),
        ):
            with self.subTest(lines=lines), self.assertRaises(INVALID):
                inspect_cart(WATCH, lines, self.old, applied=False)
        for flag in (0, 1, "true", None):
            with self.assertRaises(INVALID):
                inspect_cart(WATCH, LINES, self.old, applied=flag)
        for w in (
            None,
            replace(WATCH, item=69),
            replace(WATCH, sku="TEA-52"),
            replace(WATCH, ceiling=True),
        ):
            with self.assertRaises(INVALID):
                inspect_cart(w, LINES, self.old, applied=False)

    def test_key_mapping_cannot_swap_or_be_replaced(self):
        for keys in (("other", "second"), ("line-69", "line-68")):
            altered = deepcopy(self.new)
            for i, key in enumerate(keys):
                altered["items"][i]["key"] = key
                altered["shipping_rates"][0]["items"][i]["key"] = key
            inspect_cart(WATCH, LINES, altered, applied=True)
            with self.assertRaises(INVALID):
                pair(WATCH, LINES, self.old, altered)

    def test_before_and_after_must_preserve_each_price_not_just_the_sum(self):
        changed = deepcopy(self.new)
        for i, delta in enumerate((2, -1)):
            item = changed["items"][i]
            item["prices"].update(
                price=str(104200 + delta), regular_price=str(104200 + delta)
            )
            for key in ("line_subtotal", "line_total"):
                item["totals"][key] = str(
                    int(item["totals"][key]) + delta * item["quantity"]
                )
        inspect_cart(WATCH, LINES, changed, applied=True)
        with self.assertRaises(INVALID):
            pair(WATCH, LINES, self.old, changed)

    def test_shipping_destination_and_method_are_bound(self):
        for field in ("city", "address_1", "address_2"):
            changed = deepcopy(self.new)
            changed["shipping_address"][field] = "changed"
            changed["shipping_rates"][0]["destination"][field] = "changed"
            with self.assertRaises(INVALID):
                pair(WATCH, LINES, self.old, changed)
        self.new["shipping_rates"][0]["shipping_rates"][0]["rate_id"] = (
            "free_shipping:2"
        )
        with self.assertRaises(INVALID):
            pair(WATCH, LINES, self.old, self.new)

    def test_no_coupon_and_wrong_coupon_fail_on_opposite_steps(self):
        with self.assertRaises(INVALID):
            inspect_cart(WATCH, LINES, self.old, applied=True)
        with self.assertRaises(INVALID):
            inspect_cart(WATCH, LINES, self.new, applied=False)
        for c in ([], None, self.new["coupons"] * 2, [{}]):
            with self.assertRaises(INVALID):
                pair(WATCH, LINES, self.old, dict(self.new, coupons=c))
        with self.assertRaises(INVALID):
            inspect_cart(WATCH, LINES, dict(self.new, coupons=[]), applied=False)
        for field, val in (
            ("code", "other"),
            ("discount_type", "fixed_cart"),
            ("totals", dict(self.new["coupons"][0]["totals"], total_discount="5000")),
            ("totals", dict(self.new["coupons"][0]["totals"], total_discount_tax="1")),
        ):
            new = deepcopy(self.new)
            new["coupons"][0][field] = val
            with self.assertRaises(INVALID):
                pair(WATCH, LINES, self.old, new)

    def test_tamper_either_snapshot(self):
        bad = {
            "fees": [{}],
            "errors": [{}],
            "items_count": 2,
            "needs_shipping": 1,
            "has_calculated_shipping": False,
            "items.0.quantity": True,
            "items.0.id": 68.0,
            "items.0.type": "variation",
            "items.0.is_virtual": True,
            "items.0.backorders_allowed": 0,
            "items.1.show_backorder_badge": True,
            "items.1.sku": "TEA-51",
            "items.1.id": 68,
            "items.1.key": "line-68",
            "items.1.quantity": 1,
            "items.1.prices.price": "104201",
            "items.1.prices.regular_price": "104201",
            "items.1.prices.currency_code": "JPY",
            "items.1.totals.line_total": "208401",
            "items.1.totals.line_subtotal": "104200",
            "items.0.totals.line_total_tax": "1",
            "items.0.totals.line_subtotal_tax": 0,
            "items.1.totals.currency_minor_unit": False,
            "shipping_address.state": "other",
            "shipping_rates.0.destination.postcode": "04525",
            "shipping_rates.0.items.0.quantity": True,
            "shipping_rates.0.items.1.quantity": 1,
            "shipping_rates.0.items.1.key": "line-68",
            "shipping_rates.0.shipping_rates.0.taxes": "1",
            "shipping_rates.0.shipping_rates.0.selected": 1,
            "shipping_rates.0.shipping_rates.0.price": "1",
            "shipping_rates.0.shipping_rates.0.method_id": "flat_rate",
            "totals.total_items": "0312600",
            "totals.total_fees": "1",
            "totals.total_fees_tax": "1",
            "totals.total_tax": "1",
            "totals.total_shipping": "1",
            "totals.total_shipping_tax": 0,
            "totals.total_discount_tax": "1",
            "totals.total_discount": "-1",
            "totals.total_items_tax": "1",
            "totals.currency_minor_unit": 2,
            "totals.total_price": str(MAX + 1),
            "totals.tax_lines": [{}],
        }
        for i in (0, 1):
            for path, value in bad.items():
                with self.subTest(step=i, path=path):
                    bodies = deepcopy([self.old, self.new])
                    obj = bodies[i]
                    *parts, key = path.split(".")
                    for k in parts:
                        obj = obj[int(k) if k.isdigit() else k]
                    obj[key] = value
                    with self.assertRaises(INVALID):
                        pair(WATCH, LINES, *bodies)

    def test_missing_duplicate_or_extra_unselected_method(self):
        for i in (0, 1):
            for path in (
                ("items",),
                ("shipping_rates",),
                ("shipping_rates", 0, "items"),
                ("shipping_rates", 0, "shipping_rates"),
            ):
                for add in (True, False):
                    with self.subTest(step=i, path=path, add=add):
                        bodies = deepcopy([self.old, self.new])
                        rows = bodies[i]
                        for key in path:
                            rows = rows[key]
                        if add:
                            rows.append(dict(rows[0], selected=False))
                        else:
                            rows.pop()
                        with self.assertRaises(INVALID):
                            pair(WATCH, LINES, *bodies)


if __name__ == "__main__":
    unittest.main()
