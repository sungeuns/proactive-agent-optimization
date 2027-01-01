import unittest
from collections import defaultdict
from copy import deepcopy
from itertools import pairwise

from optional import catch_renew_switchboard_history as history
from optional import catch_renew_switchboard_history_replay as replay
from optional.catch_renew_switchboard_history_stream import changes
from optional.catch_renew_watchlist_history import DAY, WEEK
from optional.catch_renew_watchlist_history_change import Drop


class Replay(unittest.TestCase):
    def test_same_second_ambiguity_and_distant_observation(self):
        def views(now, *prices):
            return now, [("view", 1, 7, p) for p in prices]

        data = [
            views(WEEK - 1, 100),
            views(WEEK, 80, 80),
            views(WEEK + 1, 120),
            views(WEEK + 2, 98, 80),
            views(WEEK + 3, 70),
            views(WEEK + 4 + DAY, 10),
        ]
        signals = defaultdict(list)
        self.assertEqual(list(changes(data, signals)), data)
        self.assertEqual(signals, {1: [WEEK, WEEK + 1]})

    def test_hold_does_not_slide_and_lost_calendar_is_shared(self):
        times = (0, 1, 3, 5, 6, 60, 180, 1200)
        self.assertEqual(
            list(replay.batch(times, 5000, "tick")),
            [5000, 11000, 65000, 185000, 1205000],
        )
        self.assertEqual(list(replay.batch(times, 105, "lost")), [60105])
        self.assertEqual(list(replay.batch(times, 0, "silent")), [])

    def test_clock_resets_without_duplicate_in_hold(self):
        self.assertEqual(list(replay.automatic(0, 605, [])), [80, 300160, 600240])
        # The start-of-window trigger is covered by the initial read.
        self.assertEqual(
            list(replay.automatic(0, 606, [105, 5105, 305105])),
            [80, 5105, 305105, 605185],
        )

    def test_expiration_precedes_same_instant_receipt(self):
        row = Drop(15, 1, 90, 1, 16, 15)
        self.assertEqual(replay.hit(row, 2, 25, 15649), 999)
        self.assertIsNone(replay.hit(row, 2, 25, 15650))
        self.assertIsNone(replay.hit(row, 16 - WEEK, 25, 15650))
        row.end = 30
        self.assertIsNone(replay.hit(row, 16 - WEEK, 25, 15650))
        self.assertIsNone(replay.hit(row, 2, 16, 15650))

    def test_keepalive_split_equals_whole_and_ties_are_data(self):
        schedule = [80, 2080, 6090, 12180, 36035, 68000]
        for delay in (2000, 25000):
            expected = []
            stamps = [0, *[v + 350 for v in schedule], 101000]
            for a, b in pairwise(stamps):
                expected.extend(range(a + delay, b, delay))
            self.assertEqual(replay.keepalives(schedule, 0, 101, delay), len(expected))
            for a in range(101):
                self.assertEqual(
                    replay.keepalives(schedule, a, a + 1, delay),
                    sum(a * 1000 <= t < (a + 1) * 1000 for t in expected),
                )

    def test_cost_changes_and_periodic_tick_collisions(self):
        events = {k: [10000, 300000] for k in replay.CASES}
        events.update({k: [7080, 10000, 300000] for k in replay.LIVE})
        rows = [Drop(5, 1, 20, 1, 10, 5), Drop(10, 2, 40, 1, 301, 10)]
        cost = replay.cost(7, 302, rows, events)
        self.assertEqual(cost["rowSeconds"], 294)
        self.assertEqual(cost["get300"], 2)
        self.assertEqual(cost["rows300"], 2)
        self.assertEqual(cost["tick"], 1)
        self.assertEqual(cost["rowslive"], 3)

    def test_reconnection_sends_an_unchanged_view_only_to_joiner(self):
        events = {k: [] for k in replay.CASES}
        events.update({k: [80] for k in replay.LIVE})
        load = replay.cost(0, 7200, [], events)
        once = history.bill(load, 10)
        twice = history.bill(load, 10, reconnect=True)
        self.assertEqual(twice["origin"] - once["origin"], 20)
        self.assertEqual(twice["snapshots"] - once["snapshots"], 10)
        self.assertEqual(twice["connections"] - once["connections"], 10)

    def test_additional_charges_change_the_pilot_threshold(self):
        data = history.check()["markets"]["cosmetics"]
        stable, peak = data["load"], data["peak"]
        self.assertEqual(history.cheaper(stable, 300, False), 3)
        self.assertEqual(history.cheaper(stable, 300, True), 10)
        self.assertEqual(history.cheaper(stable, 300, False, 16), 11)
        self.assertIsNone(history.cheaper(stable, 300, True, 16))
        self.assertIsNone(history.cheaper(peak, 60, False))
        self.assertIsNone(history.cheaper(peak, 300, False))

    def test_frozen_report_and_counterexample(self):
        data = history.check()["markets"]["cosmetics"]
        stable, peak = data["load"], data["peak"]
        self.assertEqual(history.threshold(stable, 300, False, 10), 11)
        self.assertIsNone(history.threshold(stable, 300, True, 10))
        self.assertEqual(history.threshold(peak, 300, False, 1), 15)
        self.assertLess(
            history.bill(stable, 10, longer=True)["totalBytes"],
            history.direct(stable, 10, 300)["bytes"],
        )
        self.assertGreater(
            history.bill(peak, 10, longer=True)["totalBytes"],
            history.direct(peak, 10, 60)["bytes"],
        )
        bad = deepcopy(data)
        bad["load"]["beats25"] = bad["load"]["beatslive"] + 1
        with self.assertRaises(ValueError):
            history.verify(bad, history.portfolio.check()["markets"]["cosmetics"])
