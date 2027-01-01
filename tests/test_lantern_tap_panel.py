import unittest
from collections import Counter
from itertools import combinations
from math import comb

from optional import lantern_tap_panel as tap


def offer(value, flag=0):
    return (value, 0, 0, flag)


class FeedTests(unittest.TestCase):
    def test_choose(self):
        for n in range(1, 10):
            for m in range(n + 1):
                for k in range(1, n + 1):
                    want = sum(
                        any(j < m for j in selection)
                        for selection in combinations(range(n), k)
                    )
                    self.assertAlmostEqual(tap.chance(n, m, k), want / comb(n, k))

    def test_explicit_deliveries(self):
        # Independent hand log for five products at signup and one later listing.
        first = {i: offer(100) for i in range(5)}
        second = {**first, 0: offer(95), 1: offer(90), 2: offer(100, 1), 5: offer(50)}
        del second[4]
        third = {**second, 1: offer(86), 4: offer(80), 5: offer(40)}
        last = {**third, 4: offer(70), 3: offer(90)}
        events = (
            {"drop": {0, 1}, "flags": {2}, "gone": {4}, "new": {5}},
            {"drop": {1, 5}, "back": {4}},
            {"drop": {3, 4}},
        )
        rows = tap.aggregate([first, second, third, last], {0, 1, 3})
        for (cohort, k), data in rows.items():
            pool = (0, 1, 3) if cohort == "first" else tuple(first)
            for mode, width in (("all", 6), ("group4", 4), ("item", 1)):
                total = Counter()
                for selected in combinations(pool, k):
                    ids = {i // width for i in selected}
                    total["channels"] += len(ids)
                    for bucket in ids:
                        covered = {i for i in range(6) if i // width == bucket}
                        total["initial"] += len(covered & set(first))
                        total["entries"] += len(covered & {0, 1, 3})
                        total["first_break"] += len(covered & {2, 4})
                        total["after_break"] += int(4 in covered)
                        for day in events:
                            for action, products in day.items():
                                total[action] += len(covered & products)
                            total["bursts"] += bool(covered & day["drop"])
                            total["messages"] += any(
                                covered & products for products in day.values()
                            )
                for key, v in total.items():
                    self.assertAlmostEqual(
                        data[mode][key],
                        v / comb(len(pool), k),
                        msg=(cohort, k, mode, key),
                    )

    def test_watched_shipping_and_boundary(self):
        days = [{0: (95, v, 0, 0)} for v in (5, 0, 5, 0)]
        out = tap.aggregate(days, {0})["visible", 1]["all"]
        self.assertEqual((out["drop"], out["entries"], out["messages"]), (2, 2, 2))

    def test_pinned(self):
        saved = tap.verify()
        for run, counts in (("1", (514, 26190, 384, 43)), ("2", (89, 4320, 74, 0))):
            a = saved["source"][run]["groups"]["21/visible/20"]
            self.assertEqual(
                (a["sessions"], a["cost"]["all_drop"], a["ten_drop"], a["ten_join"]),
                counts,
            )
            r = saved["results"][run]["21/visible/20"]
            self.assertLess(r["all"]["strict_rows"], 10)
            self.assertGreater(r["all"]["strict_messages"], 50)
            self.assertGreater(r["group4"]["strict_rows"], 10)
            self.assertLess(r["group4"]["strict_signup"], 10)
