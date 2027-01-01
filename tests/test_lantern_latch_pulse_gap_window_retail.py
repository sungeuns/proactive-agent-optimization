"""Local checks for price collisions, selective follow-up and aggregate-only output."""

import unittest
from itertools import pairwise, product

from optional import lantern_latch_pulse_gap_window_retail as retail


def trial(*products, last=100):
    data = retail.blank()
    for sku in products:
        retail.product(list(sku), last, list(data.values()))
    retail.finish(data)
    for series in data.values():
        retail.verify_series(series)
    return data


class TestWindowRetail(unittest.TestCase):
    def test_conflict_mixed_with_missing_stops_comparison_on_all_channels(self):
        data = trial(
            [
                (5, 1, 2, 90),
                (3, 1, 1, 100),
                (4, 2, 1, 85),
                (4, 1, 1, 100),
                (4, 3, 1, 0),
            ]
        )
        for mode in retail.MODES:
            self.assertEqual(data[mode]["conflict"], 1)
            self.assertEqual(data[mode]["unknown"], 0)
            self.assertEqual(data[mode]["cuts"]["5"]["pairs"], 0)
        self.assertEqual(data["view"]["cuts"]["5"]["next_conflict"], 1)
        self.assertEqual(data["all"]["anchors"], 2)

    def test_missing_and_mixed_user_keys(self):
        data = trial(
            [
                (0, 1, 1, 90),
                (1, 1, 2, 0),
                (1, 1, 2, 80),
                (2, 1, 2, 80),
                (2, 1, 1, 80),
                (3, 2, 3, 80),
                (4, 1, 4, 90),
            ]
        )
        row = data["all"]["cuts"]["1"]
        self.assertEqual((row["pairs"], row["next_unknown"], row["none"]), (2, 1, 1))
        self.assertEqual((row["different_keys"], row["different_keys_changed"]), (1, 1))
        self.assertEqual(data["view"]["cuts"]["5"]["different_keys"], 0)
        self.assertEqual(data["view"]["cuts"]["5"]["higher"], 1)

    def test_tail_followup_valid_but_cannot_anchor_and_skus_never_bridge(self):
        data = trial(
            [(40, 1, 1, 90), (45, 1, 2, 80), (46, 1, 2, 100)], [(39, 1, 1, 120)]
        )["all"]
        self.assertEqual((data["tail"], data["anchors"]), (2, 2))
        self.assertEqual((data["paired_skus5"], data["changed_skus5"]), (1, 1))
        self.assertEqual(data["cuts"]["1"]["pairs"], 0)
        self.assertEqual(data["cuts"]["5"]["edge_changed"], 1)
        self.assertEqual(data["cuts"]["10"]["edge_changed"], 0)

    def test_next_observation_only_against_brute_force(self):
        times = [0, 1, 5, 10, 20, 50, 110, 171]
        for path in product((1, 2), repeat=len(times)):
            pairs = list(pairwise(zip(times, path)))
            data = trial([(t, 1, t, p) for t, p in zip(times, path)], last=400)["all"]
            for limit in retail.CUTS:
                r = data["cuts"][str(limit)]
                allowed = [(a, b) for a, b in pairs if b[0] - a[0] <= limit]
                self.assertEqual(r["pairs"], len(allowed))
                self.assertEqual(r["changed"], sum(a[1] != b[1] for a, b in allowed))
                self.assertEqual(
                    r["edge_pairs"], sum(b[0] - a[0] == limit for a, b in allowed)
                )
                self.assertEqual(r["different_keys"], r["pairs"])

    def test_fixed_observations_are_sparse(self):
        doc = retail.read()
        self.assertEqual(sum(x["rows"] for x in doc["parts"].values()), 21577969)
        overall = retail.totals(doc)
        self.assertEqual((overall["anchors"], overall["conflict"]), (17394411, 1))
        self.assertEqual(
            [overall["cuts"][str(k)]["changed"] for k in retail.CUTS], [0, 1, 2, 12, 22]
        )
        r = overall["cuts"]["5"]
        self.assertEqual((r["pairs"], r["lower"], r["higher"]), (676820, 1, 0))
        self.assertEqual((r["different_keys"], r["different_keys_changed"]), (52129, 0))
        self.assertEqual((r["none"], r["next_unknown"]), (16717531, 60))
        self.assertEqual(
            [retail.totals(doc, m)["cuts"]["5"]["changed"] for m in retail.MODES],
            [1, 0, 1, 0],
        )
        self.assertEqual(
            retail.totals(doc, selected=["electronics"])["cuts"]["5"]["pairs"], 21831
        )
        with self.assertRaises(ValueError):
            retail.totals(doc, selected=["electronics", "electronics"])
        doc["parts"]["oct"]["series"]["all"]["cuts"]["5"]["none"] -= 1
        with self.assertRaises(ValueError):
            retail.verify(doc)
