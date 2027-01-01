"""Offline WooCommerce UCP and Store API response checks, also runnable in the kit."""

import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern.cart import START, WATCH, store_cart, ucp_cart
from tools.lantern_cart import MAX, candidate, confirm, delivered


def malformed(factory, cases):
    """Change one projected JSON property per independent response."""
    for path, values in cases.items():
        for value in values:
            row = target = factory()
            *parents, field = path.split(".")
            for part in parents:
                target = target[int(part) if part.isdigit() else part]
            target[field] = value
            yield path, value, row


def check(cart, watch=WATCH):
    return confirm(
        watch, clock=lambda: START, permitted=lambda: True, fresh=lambda: cart
    )


class UcpCart(unittest.TestCase):
    def test_candidate_is_only_a_subtotal_screen(self):
        row = ucp_cart()
        self.assertIs(candidate(WATCH, row, replayed=False), True)
        lower = replace(WATCH, ceiling=94199)
        self.assertIs(candidate(lower, row, replayed=False), False)
        row["totals"].insert(2, {"type": "fulfillment", "amount": 15000})
        row["totals"][-1]["amount"] += 15000
        self.assertIs(candidate(WATCH, row, replayed=False), True)
        self.assertIsNone(check(store_cart(15000)))
        self.assertIsNone(check(row))

    def test_replayed_or_uncertain_response(self):
        for replayed in [True, None, 0, "false"]:
            with self.subTest(replayed=replayed):
                self.assertIs(candidate(WATCH, ucp_cart(), replayed=replayed), False)

    def test_malformed_or_rejected(self):
        row = ucp_cart()
        cases = {
            "ucp.status": ["error", None],
            "ucp.version": ["2026-04-09"],
            "messages": [None, [{"type": "warning", "code": "discount_code_invalid"}]],
            "currency": ["JPY"],
            "line_items": [None, [], row["line_items"] * 2],
            "line_items.0.quantity": [True, 1.0, 2],
            "line_items.0.item.id": [25, "24"],
            "line_items.0.item.price": [True, "104200", MAX + 1],
            "line_items.0.totals": [[], None],
            "line_items.0.totals.1.amount": [94201, 94200.0, True],
            "line_items.0.totals.1.type": ["subtotal"],
            "discounts.codes": [[], ["save10", "save20"]],
            "discounts.applied": [[], row["discounts"]["applied"] * 2],
            "discounts.applied.0.provisional": [True, 0, None],
            "discounts.applied.0.amount": [True, 0, -10000, "10000", 10001],
            "discounts.applied.0.code": ["other"],
            "totals": [[], None, row["totals"] * 2, row["totals"][:-1]],
            "totals.1.amount": [10000, -10001],
            "totals.2.amount": [False, 0.0, 1],
            "totals.3.amount": [94201, "94200", MAX + 1],
        }
        for path, value, bad in malformed(ucp_cart, cases):
            with self.subTest(path=path, value=value):
                self.assertIs(candidate(WATCH, bad, replayed=False), False)


class GuestCart(unittest.TestCase):
    def test_inclusive_ceiling_and_delivery(self):
        self.assertEqual(check(store_cart()), 94200)
        self.assertIsNone(check(store_cart(1)))
        self.assertEqual(delivered(WATCH, store_cart(15000)), 109200)
        self.assertEqual(
            check(store_cart(15000), replace(WATCH, ceiling=109200)), 109200
        )
        self.assertIsNone(check(store_cart(), replace(WATCH, ceiling=94199)))

    def test_japan_and_variation(self):
        jp = replace(WATCH, country="JP", region="JP13", postcode="1000001")
        row = store_cart()
        row["items"][0]["type"] = "variation"
        row["shipping_address"].update(country="JP", state="JP13", postcode="1000001")
        target = row["shipping_rates"][0]["destination"]
        self.assertIsNone(check(row, jp))
        target.update(country="JP", state="JP13", postcode="100-0001")
        self.assertEqual(check(row, jp), 94200)
        self.assertIsNone(check(row, replace(jp, item=24)))
        target["postcode"] = "100-0002"
        self.assertIsNone(check(row, jp))

    def test_only_one_selected_rate(self):
        row = store_cart()
        rates = row["shipping_rates"][0]["shipping_rates"]
        rates.insert(0, dict(rates[0], price="15000", selected=False))
        self.assertEqual(check(row), 94200)
        rates[0]["selected"] = True
        self.assertIsNone(check(row))

    def test_malformed_cart_or_wrong_watch(self):
        row = store_cart()
        cases = {
            "errors": [None, [{"code": "out_of_stock"}]],
            "fees": [[{}]],
            "items": [None, [], row["items"] * 2],
            "items_count": [True, 1.0, 0],
            "items.0.id": ["25", 25.0, 26],
            "items.0.quantity": [True, 2],
            "items.0.sku": ["L-BULK007"],
            "items.0.type": ["variable"],
            "items.0.backorders_allowed": [True, 0],
            "items.0.show_backorder_badge": [True, None],
            "items.0.totals.line_total": ["94201", 94200],
            "items.0.totals.line_subtotal": ["104201"],
            "items.0.totals.currency_minor_unit": [False],
            "coupons": [None, [], row["coupons"] * 2],
            "coupons.0.code": ["save20"],
            "coupons.0.discount_type": ["percent"],
            "coupons.0.totals.total_discount": ["10001"],
            "coupons.0.totals.total_discount_tax": ["1"],
            "coupons.0.totals.currency_code": ["USD"],
            "needs_shipping": [1, False],
            "has_calculated_shipping": [1, False],
            "shipping_address.postcode": ["04525"],
            "shipping_rates": [None, [], row["shipping_rates"] * 2],
            "shipping_rates.0.destination.country": ["JP"],
            "shipping_rates.0.items.0.key": ["another"],
            "shipping_rates.0.items.0.quantity": [True, 2],
            "shipping_rates.0.shipping_rates.0.selected": [False, 1, None],
            "shipping_rates.0.shipping_rates.0.price": ["1", 0],
            "shipping_rates.0.shipping_rates.0.taxes": ["1", "0.0", 0],
            "shipping_rates.0.shipping_rates.0.currency_minor_unit": [2, False],
            "totals.currency_code": ["JPY"],
            "totals.total_price": [
                94200,
                "094200",
                "94200 ",
                "94200.0",
                "９４２００",
                "94199",
            ],
            "totals.total_shipping": [None, "-1", "1", str(MAX + 1)],
            "totals.total_discount": ["0", "9999"],
            "totals.total_tax": ["1", 0],
            "totals.total_fees": ["1"],
        }
        for path, value, bad in malformed(store_cart, cases):
            with self.subTest(path=path, value=value):
                self.assertIsNone(check(bad))

    def test_missing_fields_and_failure(self):
        for fixture, accepts in [
            (store_cart, check),
            (ucp_cart, lambda row: candidate(WATCH, row, replayed=False)),
        ]:
            for key in fixture():
                with self.subTest(fixture=fixture.__name__, missing=key):
                    row = fixture()
                    del row[key]
                    self.assertFalse(accepts(row))
            for data in [None, True, [], 0, ""]:
                self.assertFalse(accepts(data))
        self.assertIsNone(
            confirm(
                WATCH,
                clock=lambda: START,
                permitted=lambda: True,
                fresh=Mock(side_effect=TimeoutError),
            )
        )


class HostPolicy(unittest.TestCase):
    def test_invalid_watch_cannot_start_a_cart(self):
        for change in [
            {"item": True},
            {"item": 0},
            {"sku": "bad sku"},
            {"coupon": "SAVE10"},
            {"region": "JP13"},
            {"postcode": "4524"},
            {"country": "US"},
            {"country": "JP", "region": "JP48", "postcode": "1000001"},
            {"ceiling": True},
            {"ceiling": -1},
            {"ceiling": MAX + 1},
            {"start": False},
            {"end": START},
        ]:
            with self.subTest(change=change):
                watch = replace(WATCH, **change)
                self.assertIs(candidate(watch, ucp_cart(), replayed=False), False)
                self.assertIsNone(
                    confirm(
                        watch,
                        clock=lambda: START,
                        permitted=lambda: True,
                        fresh=self.fail,
                    )
                )

    def test_consent_before_and_after(self):
        for invalid in [False, None, 1, "true"]:
            for before in (True, False):
                with self.subTest(invalid=invalid, before=before):
                    fresh = Mock(side_effect=store_cart)
                    consent = Mock(side_effect=[invalid] if before else [True, invalid])
                    self.assertIsNone(
                        confirm(
                            WATCH, clock=lambda: START, permitted=consent, fresh=fresh
                        )
                    )
                    self.assertEqual(fresh.call_count, 0 if before else 1)
                    self.assertEqual(consent.call_count, 1 if before else 2)

    def test_time_window_and_five_second_limit(self):
        for begin, finish, calls, expected in [
            (-1, 0, 0, None),
            (0, 0, 1, 94200),
            (0, 5, 1, 94200),
            (0, 6, 1, None),
            (1, 0, 1, None),
            (29, 29, 1, 94200),
            (29, 30, 1, None),
            (30, 30, 0, None),
            (0.0, 1, 0, None),
        ]:
            with self.subTest(begin=begin, finish=finish):
                fresh = Mock(side_effect=store_cart)
                clock = Mock(side_effect=[START + begin, START + finish])
                result = confirm(
                    WATCH, clock=clock, permitted=lambda: True, fresh=fresh
                )
                self.assertEqual(result, expected)
                self.assertEqual(fresh.call_count, calls)

    def test_offline_demo(self):
        cmd = [sys.executable, "-I", "-B", str(ROOT / "examples/lantern/cart.py")]
        result = json.loads(subprocess.check_output(cmd, timeout=10))
        self.assertIs(result["synthetic"], True)
        self.assertEqual(result["externalDeliveries"], 0)
        self.assertEqual(
            result["atLimit"],
            {"candidate": True, "guestChecks": 1, "confirmedKRW": 94200},
        )
        self.assertEqual(
            result["replayed"],
            {"candidate": False, "guestChecks": 0, "confirmedKRW": None},
        )
        for case in ["paidShipping", "revokedDuringCheck", "slowResponse"]:
            self.assertEqual(
                result[case],
                {"candidate": True, "guestChecks": 1, "confirmedKRW": None},
            )


if __name__ == "__main__":
    unittest.main()
