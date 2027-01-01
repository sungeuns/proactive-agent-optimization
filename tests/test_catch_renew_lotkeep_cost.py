"""A subtotal can be forgotten only when a later one covers it or a stop supersedes it."""

import io
import unittest
from copy import deepcopy
from itertools import product

from optional import catch_renew_lotkeep_cost as timing
from optional import catch_renew_lotkeep_kit as kit
from tools import offerwatch_renew_lotkeep as k
from tools import offerwatch_renew_lotkeep_cost as cost


class Prices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = kit.sample()["rows"]

    def frame(self, price):
        row = deepcopy(self.rows[1 if price == "short" else 0]["local"])
        if price == "unknown":
            row["product"] = None
        elif price != "short":
            q, s = row["stock"]["items"]
            q["unit"] = price
            s["unit"] = 50000 + price // 2
        return row

    def trail(self, prices):
        state = k.create(kit.SCOPE)
        return [
            k.publish(state, {"local": self.frame(price), "observed": i})
            for i, price in enumerate(prices, 1)
        ]

    def reduce(self, frames):
        raw = b"".join(k.encode(f) + b"\n" for f in frames)
        return cost.summarize(kit.SCOPE, io.BytesIO(raw))

    def test_all_short_gaps(self):
        for a, b, c in product((80000, 91000, 102000, "unknown", "short"), repeat=3):
            frames = self.trail([80000, a, b, c, 80000])
            snapshot = self.reduce(frames)
            for i, pair in enumerate(k.PAIRS):
                for cap in (196000, 292000, 388000):
                    verdicts = [
                        k.sync.lot.choose(
                            f["current"]["menu"],
                            kit.SCOPE["skus"],
                            *map(int, pair),
                            4000,
                            cap,
                        )["verdict"]
                        for f in frames
                    ]
                    for j, f in enumerate(frames[:-1]):
                        if verdicts[j] == verdicts[-1] == "possible":
                            self.assertEqual(
                                cost.interrupted(
                                    snapshot, f["current"]["seq"], i, cap - 4000
                                ),
                                any(
                                    x in ("over", "short") for x in verdicts[j + 1 : -1]
                                ),
                            )

    def test_gap_and_repeat(self):
        first, second, final = self.trail([91000, 92000, 91000])
        with self.assertRaises(ValueError):
            self.reduce([first, final])
        with self.assertRaises(ValueError):
            self.reduce([first, second, first])
        self.assertEqual(self.reduce([first]), self.reduce([first, first]))
        with self.assertRaises(ValueError):
            self.reduce([second])

    def test_declining_worst_case(self):
        snapshot = self.reduce(self.trail(range(99999, 99899, -1)))
        self.assertEqual([len(s) for s in snapshot["costs"]], [100] * 4)
        snapshot = self.reduce(self.trail(range(99900, 100000)))
        self.assertEqual([len(s) for s in snapshot["costs"]], [1] * 4)

    def test_corpus(self):
        data = timing.report()
        self.assertEqual(timing.old.lab.canonical(data), timing.OUT.read_bytes())
        for side in data.values():
            self.assertEqual(
                side["scenes"],
                {"expected": 21, "cost": 18, "marked": 15, "false": 0, "miss": 3},
            )
