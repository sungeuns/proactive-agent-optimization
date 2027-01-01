"""Check the sweep against independent transitions and actual registered reads."""

import itertools
import json
import unittest

from optional import catch_renew_nowfeed_sweep as m


class TestSweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = m.trial.frozen()["trial"]
        cls.values = m.amounts(cls.rows)
        cls.data = m.sweep(cls.values)

    def test_reference(self):
        self.assertEqual(self.data, json.loads(m.OUT.read_bytes()))
        row = self.data["reference"]
        for arm, live in (
            ("every", "blind"),
            ("current", "json"),
            ("peak32", "blog_both"),
        ):
            seen = [
                r["t"]
                for r in self.rows
                if r.get("answer", {}).get(live) in ("drop", "return", "again")
            ]
            self.assertEqual(len(seen), row[arm][0] + sum(row[arm][2:]))
        self.assertEqual(row["instant"], [21, 0, 0, 0])
        self.assertEqual(row["every"], [13, 8, 3, 0])
        self.assertEqual(row["current"], [8, 13, 0, 0])
        self.assertEqual(row["peak32"], [13, 8, 0, 0])

    def test_binary_paths(self):
        for body in itertools.product((1, 2), repeat=6):
            values = (2, *body, 2)
            events = m.truth(values, 1)
            starts = [i for i, v in enumerate(values) if v == 1 and values[i - 1] == 2]
            for gap in (1, 2, 3, 4):
                for first in range(1, gap + 1):
                    ticks = range(first, 7, gap)
                    n = sum(
                        any(a <= t < values.index(2, a) for t in ticks) for a in starts
                    )
                    prices = [2] + [values[t] for t in ticks]
                    transitions = sum(a > b for a, b in itertools.pairwise(prices))
                    out = m.run(values, events, m.seller(values), 1, ticks)
                    self.assertEqual(out["poll"], (n, len(starts) - n, 0, 0))
                    self.assertEqual(
                        out["current"], (transitions, len(starts) - transitions, 0, 0)
                    )
                    self.assertEqual(out["peak1"], out["poll"])
                    self.assertEqual(out["hybrid"], out["poll"])

    def test_mixed_missed_publications(self):
        for body in itertools.product((1, 2, 3), repeat=4):
            v = (3, *body, 3)
            for skip in (1, 2, 3, 4):
                frames = m.seller(v, skip)
                for first in (1, 2):
                    r = m.run(v, m.truth(v, 2), frames, 2, iter(range(first, 5, 2)))
                    self.assertLessEqual(r["current"][0], r["hybrid"][0])
                    self.assertLessEqual(r["hybrid"][0], r["poll"][0])
                    self.assertEqual(r["hybrid"][2:], (0, 0))

    def test_depth_and_gaps(self):
        values = [10, 1, 8, 4, 3, 10]
        alarms = m.run(values, m.truth(values, 5), m.seller(values), 5, [1, 4])
        self.assertEqual(alarms["peak1"], (1, 1, 0, 0))
        self.assertEqual(alarms["peak2"], (2, 0, 0, 0))
        values = [10, 1, 10, 1, 10]
        events = m.truth(values, 5)
        missed = m.seller(values, 2)
        late = m.run(values, events, missed, 5, [2, 3])
        self.assertEqual(late["unchecked"], (0, 2, 0, 1))
        self.assertEqual(late["hybrid"], (1, 1, 0, 0))
        mid = m.run(values, events, missed, 5, [1, 2, 3])
        self.assertEqual(mid["peak32"], (1, 1, 0, 0))
        self.assertEqual(mid["hybrid"], (2, 0, 0, 0))
        self.assertEqual(m.seller(values[:3], 2), missed[:3])

    def test_registration_not_new(self):
        v = [2, 1, 2]
        a = m.run(v, m.truth(v, 2), m.seller(v), 2, [1])
        self.assertEqual(a["instant"], (0, 0, 0, 0))
        self.assertEqual(a["every"], (0, 0, 0, 1))
        self.assertEqual(a["peak32"], (0, 0, 0, 0))

    def test_total_windows(self):
        self.assertEqual(len(self.data["budgets"]), 34)
        for period, z in self.data["groups"]["all"].items():
            gap = int(period)
            counts = []
            for cap in self.data["budgets"]:
                groups = itertools.groupby(v <= cap for v in self.values)
                counts.extend(
                    len(list(xs)) for j, (ok, xs) in enumerate(groups) if j and ok
                )
            self.assertEqual(z["runs"], 34 * gap)
            self.assertEqual(z["arms"]["poll"][0], sum(min(gap, n) for n in counts))
            self.assertEqual(z["arms"]["instant"][0], gap * len(counts))
            self.assertEqual(z["arms"]["peak4"], z["arms"]["poll"])
            self.assertEqual(z["reads"], 84 * 34)
            for hit, miss, _, _ in z["arms"].values():
                self.assertEqual(hit + miss, gap * len(counts))
        self.assertEqual(
            self.data["groups"]["skip"]["3"]["arms"]["hybrid"], [136, 116, 0, 0]
        )
