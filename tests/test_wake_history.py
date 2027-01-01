"""An independent day-by-day reader and source-free checks of the replay."""

import hashlib
import json
import random
import unittest
from itertools import product

from optional import wake_history as w
from tools.sale_times import Invalid


def daywise(low, fresh, stale, timer, close):
    result = []
    for mode in w.MODES:
        spent = 0
        found = set()
        used = False
        for bit in w.carry.base.BITS:
            found.update(i for i, v in enumerate(fresh) if v & bit)
            if len(found) == len(low) or spent.bit_count() == 2:
                break
            pending = any(i not in found and v & bit for i, v in enumerate(stale))
            due = bool(timer & bit)
            booked = due and bit == 512
            read = {
                "direct": False,
                "stale": pending,
                "timer": due,
                "reserve": booked or (pending and not used),
                "fill": pending or due,
                "close": pending or bool(close & bit),
            }[mode]
            if read:
                if not booked:
                    used = True
                spent |= bit
                found.update(i for i, v in enumerate(low) if v & bit)
        result.append(spent)
    return tuple(result)


class WakeHistory(unittest.TestCase):
    def test_day_by_day_reader_matches_event_arithmetic(self):
        rng = random.Random(101)
        for _ in range(3200):
            size = rng.randrange(1, 6)
            low = [rng.getrandbits(14) for _ in range(size)]
            current = rng.getrandbits(14)
            fresh = [p & current & rng.getrandbits(14) for p in low]
            stale = [(p << 1) & ~current & rng.getrandbits(14) for p in low]
            args = (low, fresh, stale, 528 & ~current, 8192 & ~current)
            self.assertEqual(w.reads(*args), daywise(*args))
            self.assertTrue(all(x.bit_count() <= 2 for x in w.reads(*args)))

    def test_replacement_outside_deadline_and_dropped_deliveries(self):
        for pattern in product(range(4), repeat=5):
            sent = lost = late = 0
            now = set()
            old = set()
            for t, k in enumerate(pattern, 9):
                if k:
                    sent |= 1 << t
                if k == 1:
                    now.add(t)
                if k == 2:
                    old.add(t + 1)
                    late |= 1 << t
                if k == 3:
                    lost |= 1 << t
            a, b, l, o, r = w.transit(sent, lost, late)
            self.assertEqual(a, sum(1 << t for t in now))
            self.assertEqual(b, sum(1 << t for t in old - now if t < 14))
            self.assertEqual(
                (l, o, r), (pattern.count(3), int(14 in old), len(old & now))
            )

    def test_current_high_history_rows_and_initial_crossing_days(self):
        for seq in product((None, 80, 100, 130), repeat=5):
            e = w.observe(100, [*seq] + [None] * 9)
            other = w.observe(100, [100] * 4 + [90] + [None] * 9)
            feeds = w.publish([e, other])
            expected = 0
            for t, p in enumerate(seq):
                if p and p < max([100] + [r for r in seq[:t] if r]):
                    expected |= 1 << t
            self.assertEqual(e[5], expected)
            for kind, (mask, rows) in feeds.items():
                self.assertEqual(rows[0] & e[0], e[0])
                self.assertFalse(rows[0] & ~e[3])
                self.assertEqual(mask, w.carry.union(rows))
                if kind in ("onceBelow", "below"):
                    self.assertEqual(rows[0], expected & mask)
            self.assertEqual(feeds["once"][0], feeds["onceBelow"][0])

    def test_holding_today_does_not_consume_tomorrows_late_read(self):
        low = [256 | 1024]
        self.assertEqual(w.reads(low, [0], [512 | 2048], 528)[3], 512 | 2048)
        self.assertEqual(w.reads([256 | 512 | 1024], [0], [512 | 2048], 528)[3], 512)
        self.assertEqual(w.reads([0], [0], [0], 0, 8192)[-1], 8192)
        self.assertEqual(w.reads([1], [1], [2], 528, 8192), (0,) * 6)

    def test_offline_days_do_not_truncate_underlying_price_runs(self):
        # The second product is also available on day 3 after an offline day 2.
        best = w.optima({1 | 4: 2, 4: 3, 0: 7})
        self.assertEqual((best["0"], best["1"], best["14"]), (0, 5, 5))

    def test_pinned_cohorts_and_predecessor_consistency(self):
        raw = w.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), w.PIN)
        d = w.verify(json.loads(raw))
        self.assertEqual((d["all"]["groups"], d["all"]["eligible"]), (56845, 103485))
        self.assertEqual(d["new"]["eligible"], 31185)
        self.assertEqual(
            d["all"]["cases"]["next"]["once"]["policy"]["stale"]["episode"], 75258
        )
        d["months"]["2026-06"]["eligible"] += 1
        with self.assertRaises(Invalid):
            w.verify(d)
