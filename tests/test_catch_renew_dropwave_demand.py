"""Aggregate demand conservation, expiration, accounting and boundary controls."""

import unittest
from collections import Counter
from itertools import combinations_with_replacement

from optional import catch_renew_dropwave_demand as w


def tiny(events):
    return w.replay("cosmetics", events)["other"]


def naive(arrivals, service, ttl):
    finishes = []
    waits = []
    for t in arrivals:
        current = [u for u in finishes if t < u or t - u < ttl]
        if current:
            done = max(current)
        else:
            done = t + service
            finishes.append(done)
        waits.append(max(0, done - t))
    return len(finishes), sum(waits), waits.count(0)


class DropWaveDemand(unittest.TestCase):
    def test_expiry_is_half_open(self):
        self.assertEqual(w.pricing([0, 8, 9, 10], 9, 0), (2, 27, 0))
        self.assertEqual(w.pricing([0, 8, 9, 108, 109], 9, 100), (2, 19, 2))
        for seq in combinations_with_replacement((0, 1, 5, 8, 9, 10, 11, 100, 109), 4):
            for duration, ttl in ((9, 0), (9, 100), (210, 1000)):
                self.assertEqual(
                    w.pricing(seq, duration, ttl), naive(seq, duration, ttl)
                )

    def test_empty_popular_and_quiet_cost(self):
        a = Counter()
        w.probe(a, 9, [], True)
        self.assertEqual((a["select"], a["attached"], a["fresh"]), (1, 1, 0))
        b = Counter()
        w.probe(b, 9, [50, 51, 100, 130, 300], False)
        self.assertEqual((b["flight"], b["short"], b["fresh"]), (4, 2, 1))
        self.assertEqual((b["selectWait"], b["attachedWait"]), (17, 0))
        self.assertEqual((b["freshInstant"], b["attachedInstant"]), (3, 5))

    def test_expiry_cancellation_and_matching_second(self):
        t = 7 * w.DAY
        row = tiny(
            [
                (0, {}, [(1, 7, 100), (1, 8, 100), (1, 9, 100)]),
                (t - 2, {1: 100}, [(1, 8, None), (1, 9, 100)]),
                (t, {1: 80}, [(1, 10, 80)]),
                (t + 1, {1: 100}, []),
                (t + 2, {1: 80}, [(1, 11, 80)]),
            ]
        )
        full = row["model"]["100"]
        self.assertEqual(full["counts"]["peak"], 2)
        self.assertEqual(full["counts"]["requests"], 3)
        self.assertEqual(full["ms"]["9"]["fresh"], 2)
        self.assertEqual(row["natural"]["tied"], 2)
        self.assertEqual(row["model"]["0"]["ms"]["9"]["attached"], 2)
        self.assertEqual(row["model"]["0"]["ms"]["9"]["fresh"], 0)

    def test_observed_rows_and_clock_boundaries(self):
        t = 7 * w.DAY
        got = tiny(
            [
                (t - 1, {1: 100}, []),
                (t, {1: 80}, [(1, 12, 80)]),
                (t + 1, {}, [(1, 12, 80), (1, 12, 80)]),
                (t + 2, {}, [(1, 9, 100)]),
                (t + 3, {}, [(1, 20, 80)]),
                (t + 3600, {}, [(1, 11, 80)]),
                (t + 3601, {}, [(1, 14, 80)]),
            ]
        )
        self.assertEqual(
            got["natural"],
            Counter(
                tied=1,
                requests=4,
                withinOne=2,
                withinTwo=2,
                withinMinute=3,
                events=1,
                sameSecond=1,
                sameOrNear=2,
                otherPrice=1,
            ),
        )

    def test_different_revision_and_invalid_price_break(self):
        t = 7 * w.DAY
        b = tiny(
            [
                (t - 1, {1: 100}, []),
                (t, {1: 70}, []),
                (t + 1, {1: 0}, []),
                (t + 2, {1: 60}, [(1, 10, 70)]),
                (t + w.DAY + 3, {1: 30}, []),
            ]
        )
        self.assertEqual(b["base"]["down"], 1)
        self.assertEqual(b["base"]["reset"], 2)
        self.assertEqual(b["base"]["invalid"], 1)
        self.assertFalse(b["natural"])

    def test_multiple_limits_same_interest_and_buy_reset(self):
        t = 7 * w.DAY
        got = tiny(
            [
                (t - 1, {2: 100}, [(2, i, 100) for i in range(100)]),
                (t, {2: 90}, []),
                (t + 1, {2: 80}, []),
                (t + 2, {2: 100}, [(2, i, None) for i in range(100)]),
                (t + 3, {2: 50}, []),
            ]
        )
        b = got["model"]["100"]
        self.assertEqual((b["counts"]["hundreds"], b["counts"]["empty"]), (1, 2))
        self.assertEqual(b["counts"]["requests"], 100)
        self.assertEqual(
            (
                b["ms"]["210"]["attached"],
                b["ms"]["210"]["select"],
                b["ms"]["210"]["fresh"],
            ),
            (3, 2, 1),
        )

    def test_rule_selection_ignores_later_outcomes(self):
        extra = {}
        w.compare(extra, 60 * w.DAY, 5, [60], 10, 9)
        w.compare(extra, 61 * w.DAY, 5, [], 10, 9)
        training = extra["train"]["10"]["9"]
        later = extra["later"]["10"]["9"]
        self.assertEqual(w.choice(training, 9), 3)
        self.assertEqual(w.choice(later, 9), "never")
        self.assertEqual(training["3"], [1, 1, 1, 1, 0])
        self.assertEqual(later["3"], [1, 0, 1, 1, 0])

    def test_pressure_and_empty_sites(self):
        data = w.frozen()
        extra = w.extension(data)
        b = data["markets"]["cosmetics"]
        self.assertEqual(b["base"]["down"], 19902)
        self.assertEqual(b["natural"]["withinTwo"], 4)
        self.assertEqual(b["model"]["10"]["counts"]["empty"], 14717)
        self.assertEqual(b["model"]["100"]["counts"]["hundreds"], 50)
        self.assertEqual(b["model"]["10"]["ms"]["9"]["fresh"], 5185)
        self.assertEqual(
            sum(extra[split]["10"]["9"]["10"][3] for split in ("train", "later")), 7235
        )
        self.assertEqual(sum(data["audit"].values()), 21577969)

    def test_unpinned_result_changes(self):
        d = w.frozen()
        b = d["markets"]["cosmetics"]["model"]["10"]["ms"]["9"]
        b["fresh"] += 1
        with self.assertRaises(ValueError):
            w.verify(d)
