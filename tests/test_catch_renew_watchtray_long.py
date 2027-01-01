"""Independent calendar and cohort checks for multi-month dismissal replay."""

import itertools
import unittest

from optional import catch_renew_watchtray_long as m


def points(values):
    return [(day * m.prior.DAY, x, ()) for day, x in enumerate(values)]


class TestLong(unittest.TestCase):
    def test_cumulative_has_no_future_selection(self):
        first = [100, 80] + [80] * 26
        a = m.study()
        b = m.study()
        m.assign(points(first + [0] * 56), a)
        m.assign(points(first + [100, 80] * 28), b)
        self.assertEqual(a["90"]["28"], b["90"]["28"])
        self.assertNotEqual(a["90"]["early"], b["90"]["early"])

    def test_late_entrants_cannot_displace_fixed_group(self):
        data = m.study()
        for origin in (27, 28, 55, 56, 83):
            m.assign(points([100] * origin + [90] * (84 - origin)), data)
        m.merge(data)
        for window, n in (("28", 1), ("56", 3), ("84", 5), ("early", 1)):
            for row in data["90"][window]["7"]:
                self.assertEqual(row["counts"]["paths"], n)
                self.assertEqual(row["counts"]["eligible"], 0)

    def test_realistic_blocked_dates(self):
        prices = [100, 85, 82, 100, 0, 85, 90, 100, 81, 0, 80, 90] * 7
        data = m.study()
        m.assign(points(prices), data)
        m.merge(data)
        for days, step in itertools.product(m.DURATIONS, m.PERIODS):
            entries = [i for i in range(2, days) if prices[i - 1] > 90 >= prices[i] > 0]
            for delay, book in enumerate(data["90"][str(days)][str(step)], 1):
                hits = 0
                visits = set(range(1 + delay, days, step))
                for i in entries:
                    end = i + 1
                    while end < days and 0 < prices[end] <= 90:
                        end += 1
                    hits += bool(visits.intersection(range(i, end)))
                self.assertEqual(book["counts"]["eligible"], len(entries))
                self.assertEqual(book["counts"]["possible"], hits)
                self.assertEqual(book["counts"]["reads"], len(visits))
                self.assertEqual(book["policies"]["compressed"]["hit"], hits)
                self.assertEqual(book["policies"]["current"]["bytes"], 10 * len(visits))

    def test_first_and_last_observations_at_boundary(self):
        data = m.study()
        m.assign(points([0] * 10 + [110, 90] + [0] * 70 + [110, 90]), data)
        m.merge(data)
        first = data["90"]["28"]["14"]
        latest = data["90"]["84"]["14"]
        self.assertEqual(sum(p["counts"]["reads"] for p in first), 16)
        self.assertEqual(sum(p["counts"]["reads"] for p in latest), 72)
        self.assertEqual(sum(p["counts"]["possible"] for p in latest), 1)
        self.assertEqual(sum(p["counts"]["eligible"] for p in latest), 14)
        absent = m.study()
        m.assign(points([100, 0, 90] * 28), absent)
        self.assertEqual(absent, m.study())

    def test_observed(self):
        data = m.frozen()
        for series in data["results"].values():
            for subset in series.values():
                for period, blocks in subset.items():
                    a = m.ab.combine(blocks)["counts"]
                    self.assertEqual(a["eligible"], int(period) * a["starts"])
                    self.assertEqual(
                        a["possible"],
                        sum(x["policies"]["raw"].get("hit", 0) for x in blocks),
                    )
        data["results"]["90"]["84"]["14"][1]["counts"]["reads"] += 1
        with self.assertRaises(ValueError):
            m.verify(data)
