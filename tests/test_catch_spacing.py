"""Clock and volume counterexamples. Keep holdout thresholds fixed."""

import itertools
import unittest
from bisect import bisect_right

from optional import catch_bundle as bundle
from optional import catch_march as march
from optional import catch_spacing as trial
from tools import offerwatch_catch_spacing as seller


def exact_outage(times, prices, cap):
    totals = [0, 0]
    for i, p in enumerate(prices):
        if i == 0 or p > cap or prices[i - 1] <= cap:
            continue
        last = i
        while last + 1 < len(prices) and prices[last + 1] <= cap:
            last += 1
        for depth in (4, 8):
            # Simulate one checkout for each possible delayed review.
            for now in range(times[i] + 900, times[i] + 3600):
                if now + 1 >= trial.DAY or now + 1 - times[i - 1] > 10800:
                    break
                j = bisect_right(times, now) - 1
                actual = bisect_right(times, now + 1) - 1
                if actual > last:
                    break
                if times[j] < times[i] + 900:
                    continue
                # A bridge on an earlier receipt still holds for later receipts.
                if not any(
                    times[x] >= times[i] + 900 and x - i + 1 < depth
                    for x in range(i, j + 1)
                ):
                    continue
                totals[depth // 4 - 1] += prices[j] == prices[actual]
    return totals


class Schedules(unittest.TestCase):
    def test_earliest_and_deadline(self):
        item = {"at": 100, "from": 120, "to": 99, "stop": 10800}
        result = seller.plan("two", item)
        self.assertEqual(
            result, {"check_at": [160, 1300, 8500], "scheduled": False, "sent": False}
        )
        self.assertEqual(seller.plan("two", item | {"stop": 1300})["check_at"], [160])
        for value in (90, None):
            self.assertEqual(
                seller.plan("two", item | {"from": value})["check_at"], [7300]
            )
        for change in (
            {"from": 99},
            {"to": 0},
            {"cap": 100},
            {"at": True},
            {"stop": 100},
            {"stop": 86501},
        ):
            with self.assertRaises(ValueError):
                seller.plan("two", item | change)
        with self.assertRaises(ValueError):
            seller.plan("unknown", item)

    def test_schedule_has_no_fabricated_prices(self):
        for policy in seller.OFFSETS:
            for start in (1, 2, 8000, 85100):
                times = list(
                    itertools.takewhile(
                        lambda t: t < 86400, seller.checks(start, True, policy)
                    )
                )
                self.assertEqual(times, sorted(set(times)))
                for a, b in itertools.pairwise([start, *times, 86400]):
                    self.assertLessEqual(b - a, 7200)

    def test_change_cancels_offset_and_equal_time_occurs_once(self):
        w = trial.h.spot.Window((0, 100, 160, 500, 540), (120, 99, 95, 97, 120), ())
        t, p = trial.timeline(w, "two")
        self.assertEqual(t[:7], [0, 100, 160, 220, 500, 540, 7740])
        self.assertEqual(p[:7], [120, 99, 95, 95, 97, 120, 120])
        self.assertEqual(
            bundle.clocks({0: False, 100: True, 160: True, 500: False, 540: False})[1],
            t,
        )

    def test_after_fifteen_minutes_more_messages_can_hide_the_high(self):
        w = trial.h.spot.Window((0, 500), (120, 99), ())
        for policy, expected in (
            ("two", [2400, 2400]),
            ("three", [0, 2400]),
            ("steady", [0, 0]),
            ("one", [0, 0]),
        ):
            t, p = trial.timeline(w, policy)
            self.assertEqual(trial.blackout(t, p, 100), expected)
        self.assertEqual(trial.blackout(*trial.h.regular(w, 300), 100)[0], 0)

    def test_bruteforce_irregular_clocks_and_end_of_day(self):
        clocks = (
            [0, 100, 160, 999, 1000, 2200, 3100],
            [0, 10999, 12000, 12300, 13400, 13500, 14000],
            [0, 84300, 84500, 85000, 85200, 85201, 85600],
        )
        paths = (
            [120, 99, 98, 98, 99, 99, 95],
            [120, 99, 98, 96, 120, 99, 100],
            [120, 120, 98, 98, 99, 99, 95],
            [120, 99, 120, 99, 120, 99, 120],
        )
        for times, prices in itertools.product(clocks, paths):
            self.assertEqual(
                trial.blackout(times, prices, 100), exact_outage(times, prices, 100)
            )

    def test_group_size_model_counts_header_warmup(self):
        for n in (1, 10, 100):
            self.assertEqual(bundle.weight(n, 0), 0)
            self.assertEqual(
                bundle.weight(n, 12), sum(bundle.sizes(n)) + 8 * bundle.sizes(n)[-1]
            )
        self.assertEqual(
            bundle.clocks({0: False, 7200: True, 7260: False})[1][:4],
            [0, 7200, 7260, 14460],
        )

    def test_heldout_and_selection_months_are_distinct(self):
        earlier = march.read()
        self.assertNotIn(earlier["sources"]["month"], trial.read()["months"])
        for rows in earlier["rows"].values():
            self.assertEqual(march.verdict(rows), {"volume": True, "score": True})
            revised = rows | {
                "two": rows["two"] | {"publications": rows["300"]["publications"]}
            }
            self.assertFalse(march.verdict(revised)["volume"])
