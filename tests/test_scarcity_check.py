"""Offline controls for guest quotes, inventory, byte accounting and chronology."""

import unittest
from copy import deepcopy

from optional import scarcity_check as s


class Scarcity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = s.read()
        cls.groups = s.verify(cls.source)
        cls.replay = s.replay(cls.source)

    def reject(self, change, index=0):
        report = deepcopy(self.source)
        change(report["waves"][index])
        with self.assertRaises(ValueError):
            s.verify(report)

    def test_independent_last_unit_carts_and_timing(self):
        self.assertEqual(self.source["distinct_openings"], 190)
        self.assertEqual(len(self.groups), 5)
        last = self.groups[0]
        self.assertEqual((last["qty"], last["guests"], last["excess"]), (1, 100, 99))
        self.assertEqual(last["fresh"]["calls"], 300)
        self.assertEqual(last["repeat"]["calls"], 100)
        self.assertEqual(last["fresh"]["body"], 490000)
        self.assertEqual(last["repeat"]["body"], 287200)
        self.assertEqual(last["existing_zero"]["body"], 303500)
        for row in self.groups:
            n = row["guests"]
            self.assertEqual(row["fresh"]["valid"], n)
            self.assertEqual(row["repeat"]["valid"], n)
            self.assertEqual(row["existing_zero"]["valid"], 0)
            self.assertEqual(row["new_zero"]["valid"], 0)
            self.assertEqual(row["existing_back"]["valid"], 1)
            self.assertEqual(row["new_back"]["valid"], 1)
            self.assertLessEqual(row["fresh"]["peak"], 3)

    def test_quote_age_uses_end_of_inventory_write(self):
        for wave, result in zip(self.source["waves"], self.groups, strict=True):
            times = [r["calls"][-1][2] for r in wave["repeat"]["rows"]]
            cutoff = wave["drop"][1]
            self.assertEqual(
                result["age_at_drop_ms"], [cutoff - max(times), cutoff - min(times)]
            )
            for limit in (1000, 3000, 9000):
                self.assertEqual(
                    result["recent_at_drop"][str(limit)],
                    sum(t > cutoff - limit for t in times),
                )

    def test_hold_period_is_not_proof_of_reserved_inventory(self):
        for wave in self.source["waves"]:
            for phase in ("before", "after_add", "after_repeat", "after_back"):
                i = wave[phase]["inventory"]
                self.assertEqual(
                    (i["hold"], i["units"], i["held"], i["reservations"], i["orders"]),
                    (60, wave["qty"], 0, 0, 0),
                )
        for key in ("held", "reservations", "orders", "stored", "units", "hold"):
            with self.subTest(key=key):
                self.reject(lambda w, k=key: w["after_add"]["inventory"].update({k: 2}))

    def test_same_hidden_public_values_with_different_inventory(self):
        one, two, three, hidden_one, hidden_three = self.source["waves"]
        levels = [
            row["before"]["product"]["low_stock_remaining"]
            for row in (one, two, three, hidden_one, hidden_three)
        ]
        self.assertEqual(levels, [1, 2, None, None, None])
        self.assertEqual(
            hidden_one["before"]["product"], hidden_three["before"]["product"]
        )
        self.assertFalse(hidden_one["zero"]["product"]["is_in_stock"])
        self.assertIsNone(hidden_one["zero"]["product"]["low_stock_remaining"])
        self.assertTrue(hidden_one["zero"]["product"]["is_purchasable"])
        self.reject(lambda w: w["zero"]["product"].update(is_in_stock=True), 3)
        self.reject(lambda w: w["zero"]["product"].update(low_stock_remaining=0), 3)
        self.reject(lambda w: w["before"]["product"]["prices"].update(price="97501"))

    def test_old_cart_status_and_amount_survive_depletion(self):
        for wave in self.source["waves"]:
            for r in wave["existing_zero"]["rows"]:
                self.assertEqual(r["calls"][0][3], 200)
                self.assertEqual(r["seen"]["total"], "100000")
                self.assertEqual(r["seen"]["maximum"], 9999)
                self.assertEqual(
                    r["seen"]["errors"], ["woocommerce_rest_product_out_of_stock"]
                )
            added = wave["new_zero"]["rows"][0]
            self.assertEqual(added["calls"][-1][3], 400)
            self.assertEqual(
                added["seen"]["reject"], "woocommerce_rest_product_out_of_stock"
            )
        self.assertEqual(
            self.replay["stale_passes"],
            {"http_and_price": 180, "also_check_low": 40, "check_errors": 0},
        )

    def test_two_checks_include_stable_period_and_skip_only_after_zero(self):
        ledger = self.replay["calls_and_response_bytes"]
        self.assertEqual(ledger["initial"], [540, 882180])
        self.assertEqual(ledger["direct"], [360, 1063560])
        self.assertEqual(ledger["per_device"], [540, 666300])
        self.assertEqual(ledger["shared"], [190, 521290])
        self.assertEqual(
            ledger["shared"][1],
            sum(
                row["after_add"]["call"][-1]
                + row["zero"]["call"][-1]
                + sum(x["calls"][0][-1] for x in row["repeat"]["rows"])
                for row in self.source["waves"]
            ),
        )

    def test_identity_stock_and_amount_mutations(self):
        for key, value in (
            ("valid", False),
            ("count", True),
            ("quantity", 2),
            ("maximum", 9999),
            ("low", None),
            ("id", 11),
            ("sku", "OTHER"),
            ("shipping", "2499"),
            ("unit", "97501"),
            ("total", "99999"),
        ):
            with self.subTest(key=key):
                self.reject(
                    lambda w, k=key, v=value: w["fresh"]["rows"][9]["seen"].update(
                        {k: v}
                    )
                )
        self.reject(
            lambda w: w["existing_zero"]["rows"][0]["seen"].update(errors=[]), 4
        )
        self.reject(lambda w: w["existing_zero"]["rows"][0]["seen"].update(valid=True))
        self.reject(
            lambda w: w["new_zero"]["rows"][0]["seen"].update(reject="different")
        )
        self.reject(
            lambda w: w["existing_back"]["rows"][0]["seen"].update(errors=[s.EMPTY])
        )

    def test_invalid_order_overlap_duplicate_session_and_empty_batch(self):
        for change in (
            lambda w: w["after_repeat"].update(begin=w["repeat"]["begin"]),
            lambda w: w["repeat"]["rows"][0]["calls"][0].__setitem__(2, w["drop"][1]),
            lambda w: w["drop"].reverse(),
            lambda w: w["fresh"]["rows"][0]["calls"].reverse(),
            lambda w: w["fresh"]["rows"].pop(),
            lambda w: w["fresh"].update(unique=[100, 99, 100]),
            lambda w: w["repeat"].update(unique=[99]),
            lambda w: w["existing_zero"]["rows"][0].update(unexpected=1),
        ):
            with self.subTest(change=change):
                self.reject(change)

    def test_wrong_route_status_or_size(self):
        for column, value in ((0, "products"), (3, 200), (4, 0), (5, 2873)):
            with self.subTest(column=column):
                self.reject(
                    lambda w, k=column, v=value: w["fresh"]["rows"][0]["calls"][
                        -1
                    ].__setitem__(k, v)
                )
        self.reject(lambda w: w["zero"]["call"].__setitem__(-1, 413))
        self.reject(
            lambda w: w["existing_zero"]["rows"][0]["calls"][0].__setitem__(-1, 2872)
        )

    def test_no_private_credentials_or_addresses_in_archive(self):
        raw = s.REPORT.read_bytes()
        for word in (
            b"Cart-Token",
            b'"key"',
            b'"token"',
            b'"raw"',
            b"postcode",
            b"04524",
            b"billing_address",
            b"shipping_address",
        ):
            self.assertNotIn(word, raw)
