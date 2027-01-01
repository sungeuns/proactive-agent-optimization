"""Independent checks and an exploratory integer-budget sweep over measured carts."""

import copy
import itertools
import json
import unittest
from unittest.mock import patch

from optional import catch_ledger_woo as lab


def no_shipping(rows, intent):
    """Give the filter a zero fee lower bound, keeping actual checkout unchanged."""
    predict = lab.estimate

    def minimum(coupon, qty):
        return predict({**coupon, "fee": 0}, qty)

    with patch.object(lab, "estimate", minimum):
        return lab.score(rows, intent, intent, "local")


def sweep(rows, intent):
    # The only use of cap is <=, so distinct observable cart totals partition
    # every integer budget. Check both ends of each constant interval.
    profiles = possible = calls = predictions = strong = 0
    for qty in lab.QUANTITIES:
        floor, end = 80000 * qty, 130000 * qty + 1
        edges = {floor, end}
        for row in rows:
            cart = row["carts"][qty - 1]
            if cart["ok"] and floor < cart["total"] < end:
                edges.add(cart["total"])
        points = sorted(edges)
        for low, high in itertools.pairwise(points):
            expected = lab.labels(intent, qty, low)
            for cap in {low, high - 1}:
                lab.exact(sorted(expected), sorted(lab.labels(intent, qty, cap)))
                truth, n = lab.run(rows, qty, cap, intent, "all")
                estimate, k = lab.run(rows, qty, cap, intent, "local")
                if truth != expected or estimate != truth or len(estimate) != k:
                    raise ValueError("mismatched cart set")
            width = high - low
            profiles += width
            if not expected:
                continue
            possible += width
            calls += width * n
            predictions += width * k
            strong += int(n >= 10 * k) * width
    return profiles, possible, calls, predictions, strong


class LedgerWoo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.FILE.read_bytes())
        cls.rows = cls.doc["rows"]
        cls.summary = lab.verify(cls.doc)

    def test_observations(self):
        self.assertEqual(len(self.rows), 30)
        self.assertEqual(sum(len(row["carts"]) for row in self.rows), 120)
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        for row in self.rows:
            for cart in row["carts"]:
                guess = lab.estimate(row["coupon"], cart["qty"])
                self.assertEqual(guess, cart["total"] if cart["ok"] else None)

    def test_checkout_quantities(self):
        a, b = self.rows[12:14]
        self.assertEqual(a["coupon"]["kind"], "fixed_cart")
        self.assertEqual(b["coupon"]["kind"], "fixed_product")
        self.assertEqual(
            [cart["total"] for cart in a["carts"]], [94000, 214000, 334000, 454000]
        )
        self.assertEqual(
            [cart["total"] for cart in b["carts"]], [94000, 187000, 280000, 373000]
        )
        self.assertEqual(
            [c["ok"] for c in self.rows[20]["carts"]], [False, False, True, True]
        )

    def test_known_intents_at_ten_manwon(self):
        for q, ids, saved in [
            (1, [1, 6, 13, 20, 25, 28], [1, 8, 10, 11, 18, 23, 29]),
            (2, [1, 6, 14, 20, 25, 28], [1, 8, 10, 14, 16, 23, 29]),
        ]:
            for intent, expected in [("campaign", ids), ("saving", saved)]:
                for method in ("all", "rules", "local"):
                    actual, calls = lab.run(self.rows, q, q * 100000, intent, method)
                    self.assertEqual(sorted(i + 1 for i in actual), expected)
                    if method == "local":
                        self.assertEqual(calls, len(expected))

    def test_imperfect_rules(self):
        for intent, target, union, lag in [
            ("campaign", 68, (68, 59), (8, 24)),
            ("saving", 74, (71, 56), (8, 24)),
        ]:
            d = self.summary[intent]
            for s, expected in [
                (d["rules"]["union"], union),
                (d["probes"]["lag"], lag),
            ]:
                self.assertEqual((s["hits"], s["extra"]), expected)
            self.assertEqual(d["probes"]["all"]["calls"], 336)
            self.assertEqual(d["probes"]["local"]["calls"], target)
            self.assertEqual(d["probes"]["local"]["correct_profiles"], 12)
            self.assertLess(d["probes"]["amount"]["hits"], target)

    def test_invalid_measurement(self):
        for where, key, value in [
            ("coupon", "campaign", "R9"),
            ("coupon", "amount", 99999),
            ("coupon", "public", 1),
            ("cart", "discount", 0),
            ("cart", "fee", 7000),
            ("cart", "total", 99001),
            ("cart", "qty", 2),
            ("cart", "start", 1),
        ]:
            changed = copy.deepcopy(self.doc)
            row = changed["rows"][0]
            record = row["coupon"] if where == "coupon" else row["carts"][0]
            record[key] = value
            with self.assertRaises(ValueError):
                lab.verify(changed)

    def test_cannot_relabel_existing_campaign(self):
        changed = copy.deepcopy(self.doc)
        row = changed["rows"][5]
        row["saved"]["id"] = row["coupon"]["id"] = 7501
        with self.assertRaises(ValueError):
            lab.verify(changed)
        changed = copy.deepcopy(self.doc)
        changed["summary"]["saving"]["rules"]["campaign"]["extra"] = 0
        with self.assertRaises(ValueError):
            lab.verify(changed)

    def test_all_integer_caps(self):
        self.assertEqual(
            sweep(self.rows, "campaign"), (500004, 406004, 11368112, 2275024, 10000)
        )
        self.assertEqual(
            sweep(self.rows, "saving"), (500004, 406004, 11368112, 2454027, 20000)
        )

    def test_unknown_shipping(self):
        for intent, calls in (("campaign", 97), ("saving", 192)):
            observed = no_shipping(self.rows, intent)
            self.assertEqual(observed["correct_profiles"], 12)
            self.assertEqual(observed["calls"], calls)
