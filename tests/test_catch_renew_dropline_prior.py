"""Independent interval, schedule, matched-budget and accounting checks."""

import unittest
from itertools import product

from optional import catch_renew_dropline_prior as d


def episode_map(rows, cap):
    # Label each affordable second by searching for its nearest preceding barrier.
    answer = {}
    for now in range(len(rows)):
        if not 0 < rows[now] <= cap:
            continue
        i = now
        while i and 0 < rows[i - 1] <= cap:
            i -= 1
        if i and rows[i - 1] > cap:
            answer[now] = i
    return answer


class DropLinePriorTest(unittest.TestCase):
    def test_every_short_path(self):
        for row in product((0, 4, 5, 8), repeat=6):
            labels = episode_map(row, 5)
            episodes = d.runs(list(enumerate(row)), 5)
            self.assertEqual([e[0] for e in episodes], sorted(set(labels.values())))
            for t in range(len(row)):
                j = d.target(episodes, t)
                self.assertEqual(None if j is None else episodes[j][0], labels.get(t))

    def test_no_credit_for_reentry_or_missing(self):
        entries = [
            (40, 100, "gap"),
            (100, 200, "over"),
            (d.SPAN - 1, d.SPAN, "censored"),
        ]
        checks = [(40, 0), (100, 1), (d.SPAN - 1, 2)]
        hits, n, old, duplicate, outside = d.confirm(entries, checks, 60, 3)
        self.assertEqual((hits, n, old, duplicate, outside), ({1: 160}, 2, 1, 0, 1))
        self.assertEqual(d.measure(entries, hits), (1, 1, 1, 1))
        self.assertEqual(
            d.confirm(entries, [(40, None), (100, None)], 60, 3), ({1: 100}, 2, 0, 1, 0)
        )
        self.assertEqual(d.confirm(entries, checks, 59, 1)[0], {0: 99})
        self.assertFalse(d.short(entries[-1]))

    def test_register_does_not_look_forward(self):
        a = d.START
        b = [(a - 3600, 300), (a - 1800, 200), (a, 100)]
        got = d.enroll(3, b + [(a + 1, 100), (a + 5, 50), (d.END, 0)], True)
        self.assertEqual(got, (3, [-1800, 0], [(0, 100), (5, 50)]))
        self.assertIsNone(d.enroll(3, b + [(a + 5, 500)], False))
        self.assertIsNone(d.enroll(3, [(a - 1, 0), (a + 1, 99)], True))
        self.assertFalse(d.runs(got[-1], 100))
        self.assertEqual(d.runs(got[-1], 98), [(5, d.SPAN, "censored")])

    def test_training_uses_half_open_hour_on_grid(self):
        past = [-1, -3600, -901, -900, -899, -72000, 0]
        for step in (6 * 3600, 86400, 604800):
            counts = d.pattern(past, step)
            for t in range(0, step, 900):
                self.assertEqual(counts[t], sum((t - v) % step < 3600 for v in past))
        self.assertEqual(d.best({}, 489), 489)
        self.assertEqual(d.best({700: 2, 600: 2, 500: 1}), 600)

    def test_uniform_average_by_exact_exhaustive_phase(self):
        entries = [
            (5, 28, "gap"),
            (29, 300, "over"),
            (6300, 7200, "over"),
            (d.SPAN - 5, d.SPAN, "censored"),
        ]
        step = 90
        k = d.SPAN // step
        points = [
            d.measure(entries, d.roll(entries, k, phase)) for phase in range(step)
        ]
        expected = tuple(
            round(sum(vals) * d.Q / step) for vals in zip(*points, strict=True)
        )
        self.assertEqual(d.avg(entries, k), expected)
        self.assertEqual(d.avg(entries, 0), (0, 0, 0, 0))

    def test_ten_boundary_without_binary_search(self):
        lengths = [3600, 3600, 60, 1, d.DAY]
        for hits in range(1, 6):
            k = 1
            while 10 * sum(min(k * v, d.SPAN) for v in lengths) < hits * d.SPAN:
                k += 1
            self.assertEqual(d.threshold(lengths, hits), k)
        self.assertEqual(d.threshold([], 0), 0)

    def test_recovery_is_unique_and_budgeted(self):
        entries = [(3600, 5 * d.DAY, "over"), (8 * d.DAY, 13 * d.DAY, "over")]
        out = {}
        d.signals(out, entries, "weekly", [(3600, 0)], 140, 2, 1, reserved=20)
        row = out["weekly"]
        self.assertEqual((row["all"], row["hour"], row["recovered"]), (2 * d.Q, d.Q, 1))
        self.assertEqual((row["checks"], row["bytes"]), (21, 21 * 48 + 2 * 24))

    def test_budgeted_lower_information(self):
        drops = [(hour * 3600, None) for hour in range(1, 31)]
        entries = [(x, x + 900, "over") for x, _ in drops if x % (5 * 3600) == 0]
        out = {}
        d.matched(entries, drops, 600, 6, out)
        self.assertEqual(out["weakBytes"]["checks"], 11)
        self.assertEqual(out["weakChecks"]["checks"], 6)
        self.assertEqual(out["localBytes"]["checks"], 21)
        self.assertEqual(out["weakBytes"]["bytes"], 16 * 30 + 48 * 11)
        self.assertEqual(d.middle(10, 2), [2, 7])
        self.assertEqual(d.middle(0, 0), [])

    def test_frozen_and_tamper(self):
        doc = d.frozen()
        group = doc["markets"]["France"]["groups"]["98"]
        self.assertEqual(group["base"]["entries"], 3883)
        self.assertEqual(group["base"]["short"], 1247)
        exact = group["limits"]["140"]["exact"]
        self.assertEqual(exact["all"], 3879 * d.Q)
        exact["bytes"] -= 1
        with self.assertRaises(ValueError):
            d.verify(doc)
