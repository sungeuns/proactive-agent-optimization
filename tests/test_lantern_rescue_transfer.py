"""First-window fallback transfer and wraparound tests."""

import random
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_rescue_transfer as m


class Grid(unittest.TestCase):
    def test_direct_utc_and_offsets(self):
        r = random.Random(8231)
        for _ in range(500):
            start = r.randrange(-100000, 500000)
            lo = start + r.randint(1, m.f.DAY)
            hi = r.randint(lo, start + m.f.DAY)
            g = m.Ranges()
            g.add(start, lo, hi)
            rows = g.values()
            relative = [int(lo <= start + i * m.GRID < hi) for i in range(1, 96)]
            wall = [
                int(lo <= start + 1 + (i * m.GRID - start - 1) % m.f.DAY < hi)
                for i in range(96)
            ]
            self.assertEqual(rows, {"relative": relative, "utc": wall})

    def test_exclusive_bounds(self):
        r = m.Ranges()
        r.add(0, 1, m.f.DAY)
        self.assertEqual(r.values()["utc"], [0] + [1] * 95)
        r.add(0, 900, 1800, -1)
        self.assertEqual(r.values()["relative"][:2], [0, 1])
        r = m.Ranges()
        r.add(1, 2, m.f.DAY + 1)
        self.assertEqual(r.values()["utc"], [1] * 96)

    def test_idle_and_active(self):
        r = m.Replay()
        # First user eligible for all offsets, second view opens an opportunity
        # just before the first timer. The real-time read would be later.
        rows = [(0, 0, 1, 100), (899, 0, 2, 94), (1350, 1, 2, 0)]
        with (
            patch.object(m.f, "watch", r.watch),
            patch.object(m.f.random.Random, "random", return_value=0.9),
        ):
            r.product(rows, 90000, m.f.blank(), "trial")
        self.assertEqual(r.stats["watches"], 2)
        self.assertEqual(r.stats["first"], 1)
        self.assertEqual(r.cost.values()["utc"][1], 1)
        self.assertEqual(r.cost.values()["relative"], [0] * 95)

    def test_loss_and_early(self):
        r = m.Replay()
        r.watch({}, [(901, 95, True), (1801, 100, False)], 0, 3000, 100, [], [])
        self.assertEqual(r.gain.values()["relative"][:3], [0, 1, 0])
        self.assertEqual(r.prompt.values()["relative"][:3], [0, 1, 0])
        self.assertEqual(r.before_return.values(), r.gain.values())

    def test_ties(self):
        part = {
            "m": {
                "cost": {"relative": [10, 5, 5] + [0] * 92},
                "gain": {"relative": [4, 4, 4] + [0] * 92},
            }
        }
        self.assertEqual(m.select(part, ["m"], "relative"), 1)
        with self.assertRaises(ValueError):
            m.select(part, [], "utc")


class Transfer(unittest.TestCase):
    def test_no_current_month_choice(self):
        doc = m.load()
        original = m.score(doc)
        doc["parts"]["feb"]["gain"]["relative"][0] = 9999
        updated = m.score(doc)
        self.assertEqual(updated["feb"]["calendars"]["relative_post"]["minute"], 15)
        for code in ("last", "past"):
            key = "relative_" + code
            self.assertEqual(
                original["feb"]["calendars"][key], updated["feb"]["calendars"][key]
            )

    def test_verified_inputs(self):
        doc = m.load()
        for field, v in (
            ("cost", 0),
            ("gain", 999999),
            ("under900", 99999),
            ("before_return", -1),
        ):
            bad = deepcopy(doc)
            bad["parts"]["nov"][field]["relative"][-1] = v
            with self.assertRaises(ValueError):
                m.verify(bad)

    def test_counts(self):
        rows = m.score(m.load())
        self.assertEqual(sum(x["eligible"] for x in rows.values()), 46183)
        self.assertEqual(sum(x["first"] for x in rows.values()), 41502)
        self.assertEqual(sum(x["watches"] for x in rows.values()), 5560118)
        for name, expected in (
            ("relative_last", (4504, 4088571)),
            ("relative_fixed", (1841, 4174644)),
            ("utc_last", (2200, 4183864)),
            ("utc_fixed", (2895, 4177315)),
        ):
            self.assertEqual(
                tuple(
                    sum(x["calendars"][name][metric] for x in rows.values())
                    for metric in ("gain", "cost")
                ),
                expected,
            )
