"""Cohort-day accounting for a hypothetical successful first cart check."""

import unittest
from itertools import pairwise, product

from optional import lantern_latch_pulse_group as g


def track(changes):
    level = 100
    out = []
    for d in range(22):
        level = changes.get(d, level)
        out.append((level - 5, 5))
    return out


class Grouped(unittest.TestCase):
    def test_no_initial_quote_and_never_group_across_enrollments(self):
        stats = g.empty()
        for size in (2, 3):
            g.record(stats, [track({1: 95, 2: 94})] * size)
        daily = stats["daily"]
        self.assertEqual((daily["all"], daily["visits"]), (105, 42))
        self.assertEqual((daily["cached_visits"], daily["conditional"]), (38, 10))
        self.assertEqual((daily["changed"], daily["dropped"]), (10, 10))
        self.assertEqual(
            daily["hybrid"],
            {
                "checks": 5,
                "group_days": 2,
                "saved": 3,
                "largest": 3,
                "notices_2": 3,
                "notices_3": 2,
                "overflow_2": 1,
            },
        )
        self.assertEqual(daily["current"], daily["hybrid"])

    def test_post_hoc_capacity_applies_to_each_visit_and_cohort(self):
        stats = g.empty()
        for n in (1, 2, 3, 4, 5, 6, 7):
            g.record(stats, [track({7: 95, 8: 99, 9: 95})] * n)
        for case in g.h.DAYS:
            for mode in g.MODES:
                row = stats[case][mode]
                count = 1 if mode == "current" and case != "daily" else 2
                self.assertEqual(row["group_days"], count * 7)
                self.assertEqual(row["notices_2"], count * (1 + 1 + 2 + 2 + 3 + 3 + 4))
                self.assertEqual(row["notices_3"], count * (1 + 1 + 1 + 2 + 2 + 2 + 3))
                self.assertEqual(row["overflow_2"], count * (1 + 2 + 3 + 4 + 5))

    def test_return_to_same_price_and_expired_sale(self):
        stats = g.empty()
        g.record(
            stats, [track({7: 95, 8: 99, 9: 95}), track({10: 90, 14: 100}), track({})]
        )
        gap = stats["gap"]
        self.assertEqual(gap["conditional"], 6)
        self.assertEqual((gap["changed"], gap["dropped"]), (1, 1))
        self.assertEqual(gap["current"]["checks"], 1)
        self.assertEqual(gap["hybrid"]["checks"], 2)
        self.assertEqual(gap["hybrid"]["group_days"], 2)
        self.assertEqual(stats["daily"]["hybrid"]["checks"], 3)

    def test_crossings_independent_of_price_drops(self):
        for prices in product((92, 95, 98), repeat=4):
            stats = g.empty()
            changes = dict(zip((7, 8, 14, 15), prices, strict=True))
            g.record(stats, [track(changes), track({})])
            levels = [unit + fee for unit, fee in track(changes)]
            for case, days in g.h.DAYS.items():
                active = False
                seen = False
                eligible = 0
                for d, level in enumerate(levels):
                    if level > 95:
                        active = seen = False
                    elif not active:
                        active = True
                    if active and d in days and not seen:
                        eligible += 1
                        seen = True
                row = stats[case]
                self.assertEqual(row["hybrid"]["checks"], eligible)
                self.assertEqual(row["hybrid"]["saved"], 0)
                current = sum(levels[i] > 95 >= levels[j] for i, j in pairwise(days))
                self.assertEqual(row["current"]["checks"], current)

    def test_pinned_and_reject_forged_counts(self):
        doc = g.read()
        first, second = doc["runs"].values()
        self.assertEqual(
            first["daily"]["hybrid"]["checks"] + second["daily"]["hybrid"]["checks"],
            1420,
        )
        self.assertEqual(
            first["gap"]["hybrid"]["group_days"]
            + second["gap"]["hybrid"]["group_days"],
            982,
        )
        self.assertEqual(second["weekly"]["hybrid"]["largest"], 37)
        for key, total in zip(g.POST_HOC, (1108, 1045, 213), strict=True):
            self.assertEqual(
                first["gap"]["hybrid"][key] + second["gap"]["hybrid"][key], total
            )
            value = first["gap"]["hybrid"][key]
            first["gap"]["hybrid"][key] = 0
            with self.assertRaises(ValueError):
                g.check(doc)
            first["gap"]["hybrid"][key] = value
        first["daily"]["dropped"] += 1
        with self.assertRaises(ValueError):
            g.check(doc)
        first["daily"]["dropped"] -= 1
        first["gap"]["hybrid"]["saved"] += 1
        with self.assertRaises(ValueError):
            g.check(doc)
        first["gap"]["hybrid"]["checks"] += 1
        with self.assertRaises(ValueError):
            g.check(doc)
