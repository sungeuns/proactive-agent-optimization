"""Independent prefix and capacity checks for store-day replay."""

import itertools
import unittest

from optional import catch_renew_roundtrip_pool as pool


def best(rows, days, extra):
    # Choose a matching against every unexpired earlier slot or leave this day unmatched.
    def walk(index, unused):
        if index == len(rows):
            return 0
        day, supply, demand = rows[index]
        unexpired = tuple(t for t in unused if t + days >= day) + (day,) * supply
        top = min(demand, len(unexpired), demand if extra is None else supply + extra)
        return max(
            n + walk(index + 1, tuple(unexpired[i] for i in selected))
            for n in range(top + 1)
            for selected in itertools.combinations(
                range(len(unexpired)), len(unexpired) - n
            )
        )

    return walk(0, ())


class TestPool(unittest.TestCase):
    def test_matchings(self):
        for seq in itertools.product(((0, 1), (1, 1), (2, 0), (0, 2)), repeat=4):
            rows = [(t, *pair) for t, pair in zip([0, 1, 3, 8], seq, strict=True)]
            load = {t: (v, 0, r) for t, v, r in rows}
            for days, extra in [(0, None), (1, None), (7, 1), (7, None), (100, None)]:
                self.assertEqual(
                    pool.allocate(load, days, extra)["used"], best(rows, days, extra)
                )

    def test_boundary(self):
        load = {2: (2, 1, 0), 9: (0, 0, 2), 10: (2, 2, 0)}
        self.assertEqual(pool.allocate(load, 6)["used"], 0)
        self.assertEqual(pool.allocate(load, 7)["used"], 2)
        self.assertEqual(pool.allocate(load, 7, 1)["used"], 1)
        self.assertEqual(pool.allocate(load, 7, first=True)["used"], 1)

    def test_streaming(self):
        for suffix in itertools.product((3, 5, 7, -1), repeat=5):
            prices = [5, *suffix]
            cells = {}
            for k, c in pool.trial.pairs(prices, 0, 5):
                cells.setdefault(k, [0] * 6)[c] += 1
            for wait in [set(), set(cells), {"0,-1,12,0"}]:
                choices = list(pool.decisions(prices, 0, 5, wait))
                scores = pool.trial.score(cells, wait)["arms"]
                for i, kind in enumerate(("learned", "first"), 1):
                    self.assertEqual(
                        sum(r[i] for r in choices), scores[kind]["requests"]
                    )
                    self.assertEqual(
                        sum(r[i] * r[3] for r in choices), scores[kind]["hits"]
                    )
                later = list(pool.decisions(prices + [7, 3], 0, 5, wait))
                self.assertEqual(choices, [r for r in later if r[0] < len(prices)])

    def test_report(self):
        doc = pool.verified()
        s = pool.summary(doc, pool.trial.PERIODS[1:])
        self.assertEqual(
            (s["episodes"], s["hits"], s["learned"]), (404115, 267156, 502159)
        )
        doc["data"]["2025Q3"]["results"]["today"]["over"] = 1
        with self.assertRaises(ValueError):
            pool.audit(doc)
