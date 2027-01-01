"""Independent elementary checks of correlated loss attribution and repairs."""

import copy
import random
import unittest
from unittest.mock import patch

from optional import catch_renew_firstwire_loss as loss


class Timings(unittest.TestCase):
    def test_paired(self):
        for a in range(7):
            for b in range(7):
                for span in range(1, 9):
                    actual = loss.change(a, b, span)
                    self.assertEqual(
                        actual, (a >= span and b < span, b >= span and a < span)
                    )

    def test_interrupt_scan_all_starts(self):
        rng = random.Random(352)
        for n in range(1, 25):
            changes = [
                (rng.randrange(25, 25 + n), rng.randrange(-7, 8)) for _ in range(40)
            ]
            for width in range(1, n + 1):
                best = max(
                    sum(weight for t, weight in changes if start <= t < start + width)
                    for start in range(25, 25 + n - width + 1)
                )
                self.assertEqual(loss.interrupt(changes, width, 25, 25 + n), best)
        self.assertEqual(loss.interrupt([], 20, 1, 21), 0)

    def test_alias(self):
        self.assertEqual(loss.delay(600, "journal0"), 0)
        self.assertEqual(loss.delay(600, "journal1"), 300)
        self.assertEqual(loss.delay(600, "fast1"), 150)
        self.assertEqual(loss.delay(599, "journal1"), 1)
        self.assertEqual(loss.delay(599, "journal60"), 301)
        for key, period, age in (
            ("journal60", 300, 60),
            ("race1", 150, 1),
            ("fast60", 150, 60),
        ):
            for t in range(300):
                when = next(
                    q for q in range(t + age, t + age + period) if q % period == 0
                )
                self.assertEqual(loss.delay(t, key), when - t)

    def test_shared_drop(self):
        t = loss.d.WEEK + 600
        log = [
            (t - 1, {2: 110, 3: 110}, [(2, 10, 100), (2, 11, 100), (3, 10, 100)]),
            (t, {2: 90, 3: 99}, [(2, 12, 100)]),
            (t + 15, {2: 90}, [(2, 10, None)]),
            (t + 50, {2: 120}, []),
        ]
        receiver = loss.Groups()
        with patch.object(loss.d, "tally", receiver.count):
            audit, _ = loss.d.replay(log, end=t + 60, work=receiver)
        self.assertEqual(audit["entries"], 2)
        self.assertEqual(receiver.usage["broadcasts"], 2)
        self.assertEqual(receiver.usage["notices"], 3)
        self.assertEqual(receiver.events, {(t, 2): [(1, 15), (16, 50)], (t, 3): []})

    def test_100_offsets(self):
        # A missing event affects all its watches and leaves empty groups in order.
        groups = [(10 + i, [(200, 900)] * (i % 7)) for i in range(209)]
        for kind in ("alone", "hour", "journal1", "fast60", "race1"):
            actual = loss.scenario(groups, 0, kind, 0, loss.d.DAY)
            pairs = []
            for n in range(100):
                wins = lost = 0
                for i, (t, rows) in enumerate(groups):
                    alt = {
                        "alone": 10**9,
                        "hour": 3600 - t,
                        "journal1": 300 - t,
                        "fast60": 150 * ((t + 209) // 150) - t,
                        "race1": 150 * ((t + 150) // 150) - t,
                    }[kind]
                    if i % 100 != n:
                        alt = min(60, alt) if kind in ("hour", "race1") else 60
                    for short, _ in rows:
                        wins += alt < short <= 300 - t
                        lost += 300 - t < short <= alt
                pairs.append([wins, lost])
            val = actual["oneIn100"]
            self.assertEqual(val["best"], max(pairs, key=loss.gap))
            self.assertEqual(val["worst"], min(pairs, key=loss.gap))
            self.assertEqual(val["sum"], list(map(sum, zip(*pairs, strict=True))))
            self.assertEqual(val["below"], sum(x < y for x, y in pairs))

    def test_failure_threshold(self):
        # 3 more than the reference, losing 3 is a tie, losing 3+1 breaks it.
        groups = [(1, [(150, 150)] * 3), (200, [(150, 150)])]
        val = loss.scenario(groups, 0, "alone", 0, loss.d.DAY)
        self.assertEqual(val["maxOne"], 3)
        self.assertEqual(val["firstBelow"], 2)
        self.assertEqual(val["windowLoss"]["300"], 4)

    def test_choose_every_lost_subset(self):
        groups = [
            (1, [(91, 353), (65, 400)]),
            (30, [(100, 115)]),
            (277, [(27, 55)]),
            (299, [(2, 3)]),
            (320, [(51, 281)]),
        ]
        for kind in loss.BACKUPS:
            outcome = loss.scenario(groups, 0, kind, 0, loss.d.DAY)
            counts = []
            for mask in range(1 << len(groups)):
                diff = 0
                for i, (t, rows) in enumerate(groups):
                    b = loss.delay(t, kind)
                    if not mask & (1 << i):
                        b = (
                            min(60, b)
                            if kind in ("race1", "race60", "hour", "day")
                            else 60
                        )
                    diff += sum(
                        int(b < span) - int(-t % 300 < span) for span, _ in rows
                    )
                counts.append((diff, mask.bit_count()))
            self.assertEqual(outcome["minGap"], min(delta for delta, _ in counts))
            self.assertEqual(
                outcome["firstBelow"],
                min((n for delta, n in counts if delta < 0), default=None),
            )

    def test_cursor_independent_boundaries(self):
        sample = [
            (t, [(n, n + 1) for n in (1, 2, 5, 59, 60, 61, 150, 151, 300, 301)])
            for t in (0, 1, 58, 59, 60, 149, 299, 300)
        ]
        report = loss.cursor(sample, 0)
        for name, expected in report.items():
            step, lag, read = map(int, name.split("/"))
            for delayed, ab in enumerate(expected):
                p = q = 0
                for t, group in sample:
                    first = (
                        next(at for at in range(0, 1200, 300) if at >= t)
                        + delayed * read
                    )
                    other = (
                        next(at for at in range(0, 1200, step) if at >= t + lag) + read
                    )
                    for span, _ in group:
                        p += other < t + span <= first
                        q += first < t + span <= other
                self.assertEqual(ab, [p, q])

    def test_empty_reference_fails(self):
        with self.assertRaises(ValueError):
            loss.interrupt([(0, 4)], 1, 1, 100)


class Frozen(unittest.TestCase):
    def test_malformed_aggregate(self):
        good = loss.frozen()
        trial = copy.deepcopy(good)
        trial["Short"]["backup"]["journal1"]["oneIn100"]["sum"][0] += 1
        with self.assertRaises(ValueError):
            loss.verify(trial)
        trial = copy.deepcopy(good)
        trial["Long"]["backup"]["alone"]["none"][1] -= 1
        with self.assertRaises(ValueError):
            loss.verify(trial)
        trial = copy.deepcopy(good)
        trial["Short"]["lastDelay"] += 1
        with self.assertRaises(ValueError):
            loss.verify(trial)
