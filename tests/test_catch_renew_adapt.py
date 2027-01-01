"""Independent small histories for causality, exact budgets, and recovery accounting."""

import unittest
from datetime import date, timedelta
from itertools import product

from optional import catch_renew_adapt as a
from optional import catch_renew_adapt_priority as b


def booking(key, day, amount=-8):
    return a.Booking(
        key,
        day - 1,
        day,
        day + 1,
        0,
        False,
        False,
        -1,
        -1,
        -1,
        amount,
        a.potential((5, -8, 4), (1, 2)),
    )


class AdaptTests(unittest.TestCase):
    def test_paired_and_late(self):
        old = (0b0011, 0b0111, 0)
        current = (0b1100, 0b1110, 0)
        self.assertEqual(
            a.paired(current, old),
            {"plus": 2, "minus": 2, "new": 1, "lost": 1, "hit_gain": 1, "hit_loss": 1},
        )

    def test_potential_without_lookahead(self):
        for tail in product((-7, -12, 8, 11), repeat=4):
            values = (10, *tail)
            report = a.potential(values, (1, 4))
            # Independent reverse search for the most recent observed normal.
            dates = []
            for t in range(1, 5):
                normals = [-v for v in values[1:t] if v < 0]
                if normals and 0 < values[t] <= 10 and values[t] < normals[-1]:
                    dates.append(t)
            self.assertEqual(report[:2], (1, int(bool(dates))))
            for blocked1, blocked2, extra in product(range(2), repeat=3):
                index = 2 + 4 * blocked1 + 2 * blocked2 + extra
                know = (
                    [-v for v in values[1:4] if v < 0]
                    if not blocked2
                    else ([-values[1]] if extra and values[1] < 0 else [])
                )
                selected = bool(know and 0 < values[4] <= 10 and values[4] < know[-1])
                hit = selected and 4 in dates
                self.assertEqual(
                    report[index], (hit and dates[0] >= 3, hit, selected and not hit)
                )
        self.assertEqual(
            a.potential((10, -12, 0, 8), (1, 3)), (0, 0) + ((0, 0, 0),) * 8
        )

    def test_prior_visit_must_have_happened(self):
        days = [date(2024, 5, 15) + timedelta(days=i * 2) for i in range(11)]
        slots = {"one": [[2]] * 7, "two": [[1, 2]] * 7}
        panels = [{"x": x} if x else {} for x in (5, 5, 5, 0, 5, 5, 5, 5, 5, 5, 5)]
        rows, _ = a.bookings(days, panels, set(), slots)
        self.assertEqual([v.prior for v in rows], [-1, -1, 2])
        self.assertEqual([v.signup for v in rows], [-1, -1, -1])
        self.assertEqual([v.regular for v in rows], [-1, -1, -1])
        self.assertTrue(all(not r.scores[0] for r in rows))
        panels[2] = {}
        rows, _ = a.bookings(days, panels, set(), slots)
        self.assertTrue(all(r.prior == -1 for r in rows))

    def test_extra_feedback_is_paid_and_delayed(self):
        rows = [booking(k, t) for t in (1, 2) for k in (0, 1, 2, 3)]
        order = {1: [0, 1, 2, 3], 2: [5, 4, 6, 7]}
        env = {"learn": [2] * 8, "normal": [2] * 8, "actual": [0] * 8}
        for price, expected, ordinary in ((-7, 4, 4), (5, 4, 5), (0, 5, 5)):
            rows[0] = booking(0, 1, price)
            for arm, chosen in (("learn", expected), ("normal", ordinary)):
                picks, _ = a.quota(rows, order, env, arm, 0)
                self.assertEqual(picks, 1 | (1 << (8 * chosen)))
        # No evidence for an unchosen item can influence the second wave.
        rows[2] = booking(2, 1, -999)
        self.assertEqual(a.quota(rows, order, env, "learn", 0)[0], 1 | (1 << 40))

    def test_daily_capacity_and_rotations(self):
        rows = [booking(i, 1) for i in range(11)]
        order = {1: list(range(11))}
        for case, shift in product(a.CASES, range(4)):
            env, _, _ = a.state(rows, case, shift)
            for arm in b.ARMS:
                extras = [
                    b.ranked(rows, order, env, arm, j)[0].bit_count() for j in range(4)
                ]
                self.assertEqual(extras, [2, 3, 3, 3])
        scores = a.score(rows, [order] * 4)
        for trial in scores.values():
            for mode in trial.values():
                for arm in mode["arms"].values():
                    self.assertEqual(arm["extras"], 44)

    def test_priority_preserves_observed_need(self):
        rows = [booking(i, 2) for i in range(4)]
        env = {"learn": [2, 0, 1, 3], "known": [0, 0, 0, 4], "actual": [0] * 4}
        order = {2: [0, 1, 2, 3]}
        self.assertEqual(b.ranked(rows, order, env, "known", 0)[0], 1)
        self.assertEqual(b.ranked(rows, order, env, "retain", 0)[0], 1 << 8)

    def test_change_happens_at_boundary(self):
        self.assertEqual([a.blocked("mid", 0, False, t) for t in (9, 10)], [1, 0])
        self.assertEqual([a.blocked("mid", 3, False, t) for t in (9, 10)], [0, 1])
        self.assertEqual(a.group(False, 1, 1, 0), "mid")
        self.assertEqual(a.group(True, 0, 1, 1), "lost")
        self.assertEqual(a.group(True, 1, 0, 0), "gained")

    def test_archive(self):
        doc = a.verify()
        self.assertEqual(
            doc["scenarios"]["stable"]["common"]["arms"]["cold"]["consult"], 35200
        )
        doc["scenarios"]["stable"]["quota"]["arms"]["learn"]["extras"] += 1
        with self.assertRaises(ValueError):
            a.validate(doc)
        other = b.verify()
        other["scenarios"]["partial"]["learn"]["timely"] -= 1
        with self.assertRaises(ValueError):
            b.validate(other)
