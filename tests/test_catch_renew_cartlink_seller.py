"""Protect CartLink's measured sale terms, controls, and blinded comparison."""

import json
import unittest
from itertools import combinations_with_replacement

from optional import catch_renew_cartlink_seller as subject


class CartLinkSeller(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(subject.TRACE.read_bytes())
        self.samples = self.data["samples"]
        self.events = self.data["events"]

    def reject(self, value, key, bad):
        prior = value[key]
        try:
            value[key] = bad
            with self.assertRaises(ValueError):
                subject.verify(self.data)
        finally:
            value[key] = prior

    def test_integrity(self):
        yes = subject.check()["observed"]
        self.assertEqual(yes["namedRequests"], 48)
        self.assertEqual(yes["eligibleNamed"], 13)
        self.assertEqual(yes["noTermsNamed"], 35)
        self.assertEqual(yes["requests"], 148)
        self.assertEqual(yes["sameProductMatrix"]["bytesAdded"], 119)
        self.assertEqual(yes["sameProductMatrix"]["uniquePlainBodies"], 1)
        self.assertEqual(yes["sameProductMatrix"]["uniqueSaleWindows"], 100)
        self.reject(self.data["activation"], "digest", "x" * 64)
        self.reject(self.data["final"], "orders", [123])

    def test_opt_in_and_retraction(self):
        sample = self.samples["before"]["extensions"]
        for name in (
            "noConstants",
            "badShipping",
            "badPair",
            "badString",
            "other",
            "otherId",
            "removed",
            "hidden",
            "tax",
            "cross",
            "protected",
            "backorders",
            "head",
            "viewSold",
            "missingStart",
            "missingEnd",
            "cancel",
            "afterCancel",
            "edge",
            "late",
            "ended",
        ):
            with self.subTest(name=name):
                self.reject(self.samples[name], "extensions", sample)
        self.reject(self.events["cross"], "route", subject.ROUTE + "/10")
        self.reject(self.events["index"], "items", 1)
        self.reject(self.events["draft"], "status", 200)

    def test_reject_unproven_stock_and_shipping(self):
        row = self.samples["active"]
        self.reject(row, "is_in_stock", False)
        self.reject(row, "is_purchasable", 1)
        self.reject(row["prices"], "currency_minor_unit", False)
        self.reject(row["prices"], "currency_code", "USD")
        self.reject(row["prices"], "price", "95001")
        self.reject(self.samples["virtual"]["extensions"][subject.NS], "shipping", 5000)
        self.reject(self.events["virtual"]["recorded"], "virtual", False)
        self.reject(self.events["backorders"]["recorded"], "managed", False)
        self.reject(self.events["stock"]["recorded"], "stock", "instock")

    def test_no_extra_fields(self):
        active = self.samples["active"]["extensions"]
        self.reject(active, subject.NS, active[subject.NS] | {"buyer": "unknown"})
        self.reject(active[subject.NS], "sale", 95000.0)
        self.reject(active[subject.NS], "sku", "CL-02")

    def test_timed_updates(self):
        self.reject(self.events["first"], "withoutDigest", "x" * 64)
        self.reject(
            self.samples["short"], "extensions", self.samples["active"]["extensions"]
        )
        self.reject(self.events["pending"]["recorded"], "displayPrice", "95000")
        self.reject(self.events["late"]["recorded"], "displayPrice", "120000")
        self.reject(self.events["edge"], "done", self.data["end"] * 1000)
        self.reject(self.samples["edge"], "on_sale", False)
        self.reject(self.events["afterCancel"], "cache", None)
        self.reject(self.events["active"], "cache", "public")

    def test_matrix_mutations(self):
        rows = self.data["grid"]["cells"]
        self.reject(rows, 1, rows[0])
        self.reject(rows[0], 5, rows[0][5] - 1)
        self.reject(rows[99], 7, self.events["active"]["withoutDigest"])
        self.reject(rows[12], 8, None)
        self.reject(rows[25][-1], "end", rows[25][1] - 1)
        self.reject(self.data["grid"], "cells", rows[1:])

    def test_same_budget_model(self):
        rows = self.data["grid"]["cells"]
        for lag in [0, 1, 999, 1000, 1001, 2499, 5000, 9999, 10000]:
            with self.subTest(lag=lag):
                got = subject.one_check(rows, lag)
                expected = max(0, 10 - lag // 1000)
                self.assertEqual(got["bestSingleCheckWithoutDates"], expected)
                self.assertEqual(got["fromPublishedStart"], expected * 10)
        for bad in (True, -1, 0.5):
            with self.assertRaises(ValueError):
                subject.one_check(rows, bad)

    def test_blind_bound_against_all_integer_ticks(self):
        # Includes overlapping, repeated and disjoint windows, and two distinct
        # pre-sale signals. Brute force tries even the ticks without any start.
        options = [(a, b) for b in range(1, 5) for a in range(b)]
        for group in combinations_with_replacement(options, 3):
            for lag in (0, 1000, 2500):
                rows = [
                    [a, b, 0, 0, 0, 0, 0, i % 2, None, {"start": a}]
                    for i, (a, b) in enumerate(group)
                ]
                expected = sum(
                    max(
                        sum(
                            i % 2 == label and a <= t and t * 1000 + lag < b * 1000
                            for i, (a, b) in enumerate(group)
                        )
                        for t in range(5)
                    )
                    for label in (0, 1)
                )
                self.assertEqual(
                    subject.one_check(rows, lag)["bestSingleCheckWithoutDates"],
                    expected,
                )


if __name__ == "__main__":
    unittest.main()
