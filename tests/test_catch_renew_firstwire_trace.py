"""Trace projection against small observable event timelines."""

import copy
import random
import unittest
from unittest.mock import patch

from optional import catch_renew_firstwire_trace as m

T = m.T
DAY = m.d.DAY


def render(rows, end):
    rec = m.Recorder()
    events = [(t + T, views, actions) for t, views, actions in rows]
    with patch.object(m.d, "tally", rec.count):
        m.d.replay(rec.prices(events, T + end), T + end, work=rec)
    return list(rec.rows())


class TestTrace(unittest.TestCase):
    def test_changes(self):
        rows = render(
            [
                (-DAY - 2, {18483: 200}, []),
                (-DAY, {933: 100}, []),
                (0, {933: 100}, []),
                (DAY, {933: 100}, []),
                (2 * DAY + 1, {933: 50}, []),
                (2 * DAY + 7, {933: 0}, []),
                (2 * DAY + 9, {933: 0}, []),
                (3 * DAY, {933: 50}, []),
            ],
            4 * DAY + 123,
        )
        self.assertEqual(
            rows,
            [
                (0, "P", 1, 100, 0),
                (2 * DAY, "P", 1, 0, 0),
                (2 * DAY + 1, "P", 1, 50, 0),
                (2 * DAY + 7, "P", 1, 0, 0),
                (3 * DAY, "P", 1, 50, 0),
                (4 * DAY, "P", 1, 0, 0),
            ],
        )
        self.assertEqual(m.summarize(rows, 4 * DAY + 123)["unknownChanges"], 3)

    def test_same_second(self):
        rows = render(
            [
                (-3, {9821: 100}, [(9821, 7413, 100)]),
                (300, {9821: 95}, [(9821, 7413, None), (9821, 7414, 100)]),
                (310, {9821: 110}, []),
                (600, {9821: 80}, []),
                (700, {9821: 80}, []),
            ],
            900,
        )
        self.assertEqual(
            rows,
            [
                (0, "+", 1, 0, 0),
                (0, "P", 1, 100, 0),
                (300, "P", 1, 95, 0),
                (300, "D", 1, 95, 0),
                (310, "P", 1, 110, 0),
                (600, "P", 1, 80, 0),
                (600, "D", 1, 80, 1),
                (600, "W", 1, 101, 300),
                (900, "-", 1, 0, 0),
            ],
        )
        summary = m.summarize(rows, 900)
        self.assertEqual(summary["activeSeconds"], 900)
        self.assertEqual(summary["pressure"]["reads"], 3)
        self.assertEqual(summary["pressure"]["broadcasts"], 1)
        self.assertEqual(summary["pressure"]["notices"], 1)

    def test_missing_and_half_open(self):
        rows = render(
            [
                (0, {}, [(829, 301, 110), (829, 302, 110)]),
                (300, {829: 110}, []),
                (400, {829: 95}, []),
                (460, {}, [(829, 301, None)]),
                (600, {}, [(829, 302, None)]),
            ],
            900,
        )
        self.assertEqual(
            [r for r in rows if r[1] == "W"],
            [(400, "W", 1, 1, 60), (400, "W", 1, 1, 200)],
        )
        summary = m.summarize(rows, 900)
        self.assertEqual(summary["pressure"]["reads"], 2)
        self.assertEqual(summary["pressure"]["missing"], 1)
        self.assertEqual(summary["hits"]["signalLong"], 1)
        self.assertEqual(summary["hits"]["pollLong"], 0)
        self.assertEqual(summary["pressure"]["notices"], 2)

    def test_zero_boundary(self):
        rows = render([(-DAY, {9: 100}, [(9, 7, 100)]), (0, {9: 80}, [])], 100)
        self.assertEqual(rows[1], (0, "P", 1, 80, 0))
        self.assertEqual(rows[2], (0, "D", 1, 80, 1))
        self.assertEqual(m.summarize(rows, 100)["hits"]["pollShort"], 1)

    def test_change_at_zero_keeps_only_current_price(self):
        for new in (80, 100, 120):
            rows = render([(-1, {29: 100}, [(29, 30, 100)]), (0, {29: new}, [])], 100)
            prices = [r for r in rows if r[1] == "P"]
            self.assertEqual(prices, [(0, "P", 1, new, 0)])
            self.assertEqual(m.summarize(rows, 100)["kinds"]["D"], int(new == 80))
        self.assertEqual(render([(-1, {29: 100}, []), (0, {29: 0}, [])], 100), [])

    def test_unknown_input(self):
        with self.assertRaises(ValueError):
            m.summarize([(1, "P", 1, 99, 0), (1, "W", 1, 1, 1)])
        with self.assertRaises(ValueError):
            m.summarize([(1, "+", 1, 0, 0), (0, "-", 1, 0, 0)])
        with self.assertRaises(ValueError):
            m.summarize([(1, "+", 1, 0, 0), (1, "P", 1, 99, 0), (2, "D", 1, 99, 1)])

    def test_replay_prices_against_latest_observation(self):
        gen = random.Random(352)
        for i in range(10):
            observations = {}
            for day in range(-3, 7):
                for sec in (0, 1, 60, 65, 3600, 77000):
                    if gen.randrange(4) == 0:
                        observations[day * DAY + sec] = gen.choice([0, 50, 60, 60, 75])
            end = 7 * DAY
            rows = render(
                [(t, {45325: p}, []) for t, p in sorted(observations.items())], end
            )
            changes = {t: p for t, k, _, p, _ in rows if k == "P"}
            probe = {0}
            for t in observations:
                probe.update([t - 1, t, t + DAY - 1, t + DAY, t + DAY + 1])
            for t in sorted(probe | set(changes)):
                if not 0 <= t < end:
                    continue
                seen = max((u for u in observations if u <= t), default=-2 * DAY)
                expected = observations[seen] if t - seen < DAY else 0
                current = max((u for u in changes if u <= t), default=None)
                self.assertEqual(changes.get(current, 0), expected, (i, t))

    def test_exact_totals(self):
        data = m.frozen()
        self.assertEqual(data["kinds"]["+"], 381002)
        self.assertEqual(data["pressure"]["broadcasts"], 17649)
        self.assertEqual(data["pressure"]["reads"], 883815710)
        self.assertEqual(data["pressure"]["requests"], 8858898)
        for name, key in (
            ("kinds", "W"),
            ("pressure", "requests"),
            ("hits", "signalShort"),
        ):
            broken = copy.deepcopy(data)
            broken[name][key] -= 1
            with self.assertRaises(ValueError):
                m.verify(broken)
