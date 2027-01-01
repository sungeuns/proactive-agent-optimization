"""Price continuity and reminder timing for observed first drops."""

import copy
import unittest
from collections import Counter

from optional import catch_renew_firstlook_demand as d

T = d.WEEK + d.DAY


def replay(events, end=2 * d.DAY):
    rows = (
        (T + t, {1: p} if p is not None else {}, [(1, u, v) for u, v in a])
        for t, p, a in events
    )
    return d.replay(rows, T + end)[1]["all"]


class FirstLook(unittest.TestCase):
    def test_audience_reset(self):
        row = replay(
            [
                (-90, 100, [(1, 100), (2, 100), (3, 100), (4, 100)]),
                (-60, 100, [(1, None), (2, 100), (2, None), (3, 100), (3, 110)]),
                (0, 95, [(4, 95), (5, 100)]),
                (60, 100, []),
                (120, 95, [(4, 100)]),
                (180, 95, []),
                (181, 100, []),
                (182, 95, []),
            ]
        )
        # 5 enters at 120, 4 enters at 182. The second crossing for 5 is ignored.
        self.assertEqual(row["opportunities"], 2)
        self.assertEqual(row["single"], 1)
        self.assertEqual(row["signal60Short"], 1)

    def test_confirmation_at_deadline(self):
        base = [(-3600, 100, [(1, 100)]), (0, 95, [])]
        row = replay([*base, (59, 95, []), (60, 94, [])])
        self.assertEqual(row["signal60Long"], 0)
        self.assertEqual(row["poll3600Short"], 1)
        other = replay([*base, (60, 95, []), (61, 94, [])])
        self.assertEqual(other["signal60Short"], 1)
        self.assertEqual(other["addEither"], 1)

    def test_gap_and_rearm(self):
        for until, match in ((d.DAY, 1), (d.DAY + 1, 0)):
            row = replay([(-until, 100, [(1, 100)]), (0, 95, [])])
            self.assertEqual(row["opportunities"], match)
        row = replay([(-10, 100, [(1, 100)]), (0, 95, []), (d.DAY + 1, 95, [])])
        self.assertEqual(row["end_stale"], 1)
        self.assertEqual(row["signal5Short"], 0)
        self.assertEqual(row["signal5Long"], 1)
        reset = replay([(-10, 100, [(1, 100)]), (-1, 0, []), (0, 95, [])])
        self.assertFalse(reset)

    def test_terminate_before_price(self):
        row = replay(
            [(-61, 100, [(1, 100)]), (0, 95, []), (60, 95, [(1, None)]), (61, 120, [])]
        )
        self.assertEqual(row["end_action"], 1)
        self.assertEqual(row["signal60Long"], 0)
        self.assertEqual(row["single"], 1)

    def test_expiry_and_warmup(self):
        rows = [
            (0, {1: 100}, [(1, 1, 100)]),
            (120, {1: 100}, [(1, 2, 100), (1, 3, 100)]),
            (130, {1: 95}, []),
            (d.WEEK - 1, {1: 100}, [(1, 2, 100)]),
            (d.WEEK, {1: 95}, []),
        ]
        audit, groups = d.replay(rows)
        self.assertEqual(audit["warmup"], 3)
        self.assertEqual(groups["all"]["opportunities"], 1)
        expired = replay(
            [(-d.WEEK + 60, 100, [(1, 100)]), (-1, 100, []), (0, 95, []), (60, 95, [])]
        )
        self.assertEqual(expired["end_expiry"], 1)
        self.assertEqual(expired["signal60Long"], 0)

    def test_cadence_anchored_to_cart(self):
        for age in (1, 59, 299, 300, 302, 3599, d.DAY - 25, d.DAY, 4 * d.DAY + 1):
            row = Counter()
            d.tally(row, age, 30, 601, "price")
            for period in d.POLL:
                for label, duration in (("Short", 30), ("Long", 601)):
                    visits = range(period, d.WEEK, period)
                    self.assertEqual(
                        row[f"poll{period}{label}"],
                        any(age <= t < age + duration for t in visits),
                    )

    def test_broadcast_counts_nonqualifying_and_repeats(self):
        work = d.Work()
        events = [
            (T - 300, {1: 100}, [(1, 1, 100), (1, 2, 80)]),
            (T, {1: 95}, [(1, 3, 105)]),
            (T + 6, {1: 100}, []),
            (T + 12, {1: 95}, []),
            (T + 90, {1: 95}, []),
        ]
        audit, _ = d.replay(events, T + 300, work)
        self.assertEqual(audit["entries"], 2)
        self.assertEqual(work.usage["notices"], 5)
        self.assertEqual(work.usage["watches"], 3)
        self.assertEqual(work.usage["poll300"], 2)
        self.assertEqual(work.export()["sample"]["single"], 1)

    def test_first_sku_day_and_rounding(self):
        work = d.Work()
        work.offer(7, T + 1, T - 3000, 10000)
        work.offer(7, T, T - 1000, 100)
        work.offer(7, T, T - 2000, 320)
        work.offer(7, T, T - 2000, 310)
        work.offer(7, T + d.DAY, T, 61)
        self.assertEqual(
            work.export()["calculator"], [[61000, 0, 60000], [300000, 84600000, 60000]]
        )
        for span in (2, 59, 60, 61, 299, 300, 301, d.DAY, d.DAY + 1):
            for wait in (0, 1, 59, 60, 61, 299, 300, d.DAY - 1):
                length, daily, signal = d.coarse(span, wait)
                self.assertLessEqual(length, span * 1000)
                self.assertGreaterEqual(daily, wait * 1000)
                self.assertEqual(signal < length, 60 < span)

    def test_delivery_during_warmup_excluded(self):
        work = d.Work()
        work.active[1][1] = d.WEEK - 600
        work.finish(1, 1, d.WEEK + 300)
        self.assertEqual(work.usage["poll300"], 1)

    def test_frozen(self):
        data = d.frozen()
        for field in ("addShort", "phase0Long", "opportunities", "end_action", "base"):
            broken = copy.deepcopy(data)
            if field == "base":
                broken["base"] = "changed"
            else:
                broken["groups"]["all"][field] += 1
            with self.assertRaises(ValueError):
                d.validate(broken)
