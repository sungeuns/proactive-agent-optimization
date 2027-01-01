"""Check peak counts independently of delivery outcomes."""

import random
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_persist_volume as m


def changes(times):
    return [(t, 88 if i % 2 == 0 else 99, False) for i, t in enumerate(times)]


class Volume(unittest.TestCase):
    def test_boundary_and_interruption(self):
        rows = changes([1, 24, 25, 295, 324])
        self.assertEqual(m.counts(0, rows, 100, 331)["30s"], 2)
        self.assertEqual(m.counts(0, changes([295, 324]), 100, 330)["30s"], 0)
        self.assertEqual(m.counts(0, rows, 100, 8640)["144m"], 0)
        self.assertEqual(m.counts(0, rows, 100, 8641)["144m"], 5)

    def test_naive_per_gap(self):
        rng = random.Random(18730)
        for _ in range(400):
            user = rng.randrange(10000)
            stop = rng.randint(1, 86400)
            times = sorted(rng.sample(range(1, stop), min(30, stop - 1)))
            result = m.counts(user, changes(times), 100, stop)
            for key, (period, utc) in m.SCOPES.items():
                origin = m.h.phase(user, period, utc)
                peaks = [0]
                for lo in range(origin - period, stop, period):
                    hi = lo + period // 10
                    if hi < stop:
                        peaks.append(sum(lo <= t + 5 < hi for t in times))
                self.assertEqual(result[key], max(peaks))

    def test_unknown_collisions_and_repeat_views(self):
        # Same-second conflict becomes one unknown. Repeated identical views
        # and a return to the previous known value add no confirmed change.
        rows = [
            (0, 0, 1, 100),
            (1, 0, 2, 100),
            (1, 0, 3, 101),
            (2, 0, 4, 0),
            (3, 0, 5, 100),
            (4, 0, 6, 100),
            (5, 0, 7, 90),
            (6, 0, 1, 95),
        ]
        with patch.object(m.h, "SCENARIOS", {}):
            r = m.Replay()
            r.product(rows, 86400, {}, "")
        self.assertEqual(r.data["coverage"]["watches"], 1)
        self.assertEqual(r.volume["states"]["total"], 3)
        self.assertEqual(r.volume["known"]["total"], 1)

    def test_exact_cuts(self):
        row = m.Counter()
        for n in (0, 1, 2, 7, 8, 29, 30, 312, 313):
            m.add(row, n)
        self.assertEqual([row[str(k)] for k in m.CUTS], [8, 7, 5, 3, 1])
        self.assertEqual(row["maximum"], 313)

    def test_early_eligibility_keeps_subsequent_changes(self):
        with patch.object(m.h, "SCENARIOS", {}):
            r = m.Replay()
            r.watch(0, changes([5, 20, 55]), 0, 180, 100, [0, 5, 20, 55])
        self.assertEqual(r.sends, 1)
        self.assertEqual(r.volume["states"]["total"], 3)

    def test_pins_and_tampering(self):
        doc = m.load()
        volumes = m.combine(doc)
        self.assertEqual(volumes["states"]["1"], 89349)
        self.assertEqual(
            sum(p["coverage"]["watches"] for p in doc["parts"].values()), 5560118
        )
        for field, value in [("1", 0), ("2", -1), ("30", 1.5), ("maximum", 0)]:
            altered = deepcopy(doc)
            altered["parts"]["nov"]["volume"]["states"][field] = value
            with self.assertRaises(ValueError):
                m.verify(altered)


if __name__ == "__main__":
    unittest.main()
