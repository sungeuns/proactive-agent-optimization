"""Cross-check the Store API, grants and independent paired-campaign rerun."""

import unittest
from copy import deepcopy
from itertools import product

from optional import catch_renew_firstgrant_native as study


class Funding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = study.frozen()
        cls.multi = study.frozen_pairs()
        cls.summary = study.check()

    def reject(self, name, path, replacement, *, locked=True, two=False):
        doc = deepcopy(self.multi if two else self.main)
        rows = doc["stores"][0]["waves"]
        parent = next(
            r
            for r in rows
            if r["name"] == name and r["pooled" if two else "locked"] == locked
        )
        for key in path[:-1]:
            parent = parent[key]
        was = parent[path[-1]]
        self.assertNotEqual(was, replacement)
        parent[path[-1]] = replacement
        with self.assertRaises(ValueError):
            (study.pairs if two else study.summarize)(doc)

    def test_capacity(self):
        for money, a, b in product(range(0, 20001, 100), range(5), range(5)):
            choices = [j for j in range(5) if j * 5000 <= money and j <= a and j <= b]
            self.assertEqual(study.capacity([money, a, b]), max(choices))

    def test_bounds(self):
        for v in (-1, False, None, "1", 1.0):
            with self.assertRaises(ValueError):
                study.capacity([5000, v, 1])

    def test_unlocked(self):
        r = self.summary["total"]["snapshot"]
        self.assertEqual(
            (r["requests"], r["granted"], r["over"], r["possible"]), (64, 64, 44, 20)
        )
        self.assertEqual(
            (r["excessA"], r["excessB"], r["budgetAboveKRW"]), (16, 16, 75002)
        )

    def test_locked(self):
        r = self.summary["total"]["locked"]
        self.assertEqual(
            (r["requests"], r["possible"], r["granted"], r["over"]), (64, 20, 20, 0)
        )
        self.assertEqual(r["shippingKRW"], 100000)
        self.assertEqual(r["under"], 0)

    def test_cut(self):
        self.reject("cutBudget", ["adjust", "limits", 0], 5000)

    def test_cached_stock(self):
        self.reject("cutStock", ["requests", 0, "limits", 2], 4)

    def test_stale_accepted(self):
        self.reject("sold", ["requests", 0, "decision"], "granted")

    def test_gate(self):
        self.reject("budget", ["requests", 0, "barrier"], 1)

    def test_snapshot(self):
        self.reject("all", ["requests", 0, "filled"], 1, locked=False)

    def test_bad_timing(self):
        self.reject("stockA", ["requests", 0, "end"], 1)

    def test_preexisting_hold(self):
        self.reject("stockB", ["prime", 0, 5, 1, 1], 2)

    def test_unfunded_total(self):
        self.reject("all", ["view", 1, "cart", 6, 3], 115000)

    def test_bad_visible_cart(self):
        self.reject("all", ["view", 1, "cart", 7], "flat_rate")

    def test_out_of_stock(self):
        self.reject("sold", ["view", 0, "cart", 6, 4], [])

    def test_expiry(self):
        self.reject("expire", ["next", 0, "decision"], "repeat")

    def test_extension(self):
        self.reject("expire", ["expired", 0, "saved"], 5000)

    def test_unavailable_reissue(self):
        self.reject("expire", ["next", 1, "decision"], "full")

    def test_duplicate(self):
        self.reject("repeat", ["again", 0, "decision"], "granted")

    def test_lost_row(self):
        self.reject("all", ["issued", "entries"], [])

    def test_lost_decline(self):
        self.reject("after", ["decline", "limits", 1], 4)

    def test_missing_trim(self):
        self.reject("after", ["trim", "entries", 1, 3], 0)

    def test_after_reactivation(self):
        self.reject("after", ["return", "entries", 3, 3], 0)

    def test_reserved_stock(self):
        self.reject("after", ["final", "reserved"], 1)

    def test_incorrect_replay(self):
        self.reject("all", ["final", "woo", 1, 1], 1)

    def test_after(self):
        for store in self.main["stores"]:
            row = next(r for r in store["waves"] if r["name"] == "after")
            outcomes = [
                sum(v["ok"] for v in row[k]) for k in ("view", "limited", "restored")
            ]
            self.assertEqual(outcomes, [4, 1, 1])

    def test_paired(self):
        r = self.summary["paired"]["total"]
        self.assertEqual(
            (r["local"]["possible"], r["local"]["granted"], r["local"]["over"]),
            (24, 32, 8),
        )
        self.assertEqual(
            (r["pooled"]["possible"], r["pooled"]["granted"], r["pooled"]["over"]),
            (24, 24, 0),
        )

    def test_cross_campaign_total(self):
        self.reject("room", ["view", 3, "cart", 6, 3], 115000, two=True)

    def test_other_pool(self):
        self.reject("both", ["requests", 0, "other"], 3, two=True)

    def test_budget_is_local(self):
        self.reject("separate", ["requests", 2, "decision"], "granted", two=True)

    def test_missing_grant(self):
        self.reject("room", ["requests", 3, "record", "n"], 0, two=True)

    def test_campaign_id(self):
        self.reject("first", ["requests", 3, "trace", 0], 0, two=True)

    def test_duplicate_race(self):
        self.reject("room", ["requests", 2, "taken"], 2, two=True)

    def test_store_bound(self):
        data = deepcopy(self.multi)
        data["stores"][0]["orders"] = 1
        with self.assertRaises(ValueError):
            study.pairs(data)

    def test_provenance(self):
        data = deepcopy(self.main)
        data["sources"].popitem()
        with self.assertRaises(ValueError):
            study.summarize(data)
