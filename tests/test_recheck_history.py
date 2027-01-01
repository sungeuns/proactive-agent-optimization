import unittest
from itertools import product

from optional import recheck_history as r


class RecheckHistory(unittest.TestCase):
    def test_exhaustive_winner_and_fallback(self):
        for n in range(2, 5):
            for old in sorted({tuple(sorted(p)) for p in product((1, 2, 3), repeat=n)}):
                for now in product((1, 2, 3), repeat=n):
                    eligible = [i for i, v in enumerate(now) if v <= old[0]]
                    winner = (
                        min(eligible, key=lambda i: (now[i], i)) if eligible else None
                    )
                    c = r.empty()
                    r.count(c, old, now)
                    self.assertEqual(c["switch"], winner not in (None, 0))
                    self.assertEqual(
                        c["reprice_winner"],
                        winner is not None and (winner != 0 or now[winner] != old[0]),
                    )
                    self.assertEqual(c["full_if_changed"], n if old != now else 0)
                    self.assertEqual(
                        c["changed_items"],
                        sum(a != b for a, b in zip(old, now, strict=True)),
                    )
                    for k, metric in [
                        (1, "strict_loss"),
                        (2, "top_two_fallback_wrong"),
                    ]:
                        found = winner if old[:k] != now[:k] else 0
                        self.assertEqual(c[metric], found != winner)

    def test_missing_is_not_disproof(self):
        c = r.empty()
        for values in ((100, None, 90), (100, None, 110), (None, 100, 90)):
            r.count(c, (100, 110, 120), values)
        self.assertEqual(
            (c["attempts"], c["incomplete"], c["partial_proof"]), (3, 3, 1)
        )
        self.assertEqual(c["strict_loss"], 0)

    def test_unchanged_ties_and_strict_threshold(self):
        c = r.empty()
        for values in ((100, 100, 100), (100, 100, 95), (100, 100, 90), (100, 99, 90)):
            r.count(c, (100, 100, 100), values)
        self.assertEqual(
            [
                c[k]
                for k in (
                    "strict_loss",
                    "lower5",
                    "lower10",
                    "hidden_unique",
                    "top_two_wrong",
                    "top_two_fallback_wrong",
                )
            ],
            [3, 3, 2, 0, 3, 2],
        )

    def test_no_forward_fill_or_selection_from_future(self):
        prices = {1: {1: 110, 2: 100}, 4: {1: 90, 2: 100, 3: 10}, 8: {1: 120, 2: 110}}
        c = r.compare(prices, 8, [(1, [([1, 2], True)])], True)
        self.assertEqual(c["all"]["1"]["incomplete"], 1)
        self.assertEqual(c["all"]["3"]["strict_loss"], 1)
        self.assertEqual(c["all"]["7"]["unavailable"], 1)
        self.assertEqual(c["all"]["14"]["attempts"], 0)
        self.assertEqual(c["matched"]["3"]["attempts"], 0)
        self.assertEqual(c["packed"], c["all"])

    def test_digests_and_counts(self):
        data = r.load()
        c = r.combine(data)["1"]
        self.assertEqual(
            (c["complete"], c["stable"], c["strict_loss"]), (840187, 749284, 6364)
        )
        self.assertEqual(r.combine(data, segment="packed")["7"]["strict_loss"], 487)
        for b in r.combine(data, "promotions").values():
            self.assertEqual(b["strict_loss"], 0)
        data["prices"]["2026-11"]["all"]["1"]["items"] = False
        with self.assertRaises(ValueError):
            r.check(data)
