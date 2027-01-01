"""Independent second-by-second reads and enumeration of all short jitter paths."""

import random
import unittest
from copy import deepcopy
from fractions import Fraction

from optional import lantern_bridge_history as b


def brute(wins, start, stop, mode):
    begin, end = wins[0]

    def ok(t):
        return any(a <= t < z for a, z in wins)

    def paths(t, due):
        if t >= stop:
            return [(due, Fraction(1))]
        return [
            (seq, weight * share)
            for dt, share in ((300, Fraction(1, 31)), (360, Fraction(30, 31)))
            for seq, weight in paths(t + dt, (*due, t))
        ]

    score = fast = reads = Fraction(0)
    ticks = range(start // 60 * 60 + 60, stop, 60)
    for due, prob in paths(ticks.start, ()):

        def check(t, due=due):
            if mode == "old":
                return t in due
            if mode == "plus":
                return ok(t) or t in due
            return ok(t) if t % 600 else t in due

        for t in ticks:
            if check(t):
                reads += prob
                if ok(t):
                    score += prob * (t < end)
                    fast += prob * (t < min(end, begin + 60))
                    break
    return float(score), float(fast), float(reads)


def series(wins, start, stop):
    eligible = {t for a, z in wins for t in range(a, z)}

    def probe(period, delay, skip):
        fresh = 0
        pending = None
        for t in range(start + 1, stop):
            if t in eligible and t % period == 0 and not (skip and t % 600 == 0):
                fresh += 1
                pending = t + delay
            if pending == t and t in eligible:
                return t, fresh
        return stop, fresh

    return probe


class Bridge(unittest.TestCase):
    def test_exhaustive_probabilities(self):
        cases = [
            (0, 60, [(1, 60)]),
            (0, 61, [(1, 61)]),
            (0, 1801, [(2, 59), (600, 601), (1200, 1201), (1800, 1801)]),
            (552, 2400, [(600, 610), (1030, 1192), (1195, 1320)]),
            (0, 2600, [(360, 420), (480, 560), (720, 810), (1370, 2430)]),
        ]
        gen = random.Random(408)
        for _ in range(250):
            start = gen.randint(0, 1199)
            stop = start + gen.randint(9, 2160)
            cuts = sorted(
                gen.sample(range(start + 1, stop + 1), gen.choice((2, 4, 6, 8)))
            )
            cases.append((start, stop, list(zip(cuts[::2], cuts[1::2], strict=True))))
        for start, stop, wins in cases:
            for mode in ("old", "plus", "guard"):
                expected = brute(wins, start, stop, mode)
                actual = b.minutes(wins, start, stop, mode)
                for old, new in zip(expected, actual, strict=True):
                    self.assertAlmostEqual(old, new, places=9)

    def test_idle_schedule(self):
        r = b.Replay()
        ordinary = missing = 0
        for start in range(0, 1800, 29):
            stop = start + 1280
            r.watch(start, stop, [])
            # Ineligible at all observable minutes. Sentinel ends before first minute.
            for mode in ("old", "guard"):
                avg = (
                    brute([(start + 1, start + 2)], start, stop, mode)[2]
                    if start % 60 != 59
                    else brute([(start + 2, start + 3)], start, stop, mode)[2]
                )
                if mode == "old":
                    ordinary += avg
                else:
                    missing += avg
        table = r.finish(0)["minutes"]
        self.assertEqual(table["old"]["private"], round(ordinary * b.UNIT))
        self.assertEqual(table["plus"]["private"], round(ordinary * b.UNIT))
        self.assertEqual(table["guard"]["private"], round(missing * b.UNIT))

    def test_against_seconds(self):
        rng = random.Random(3987)
        for _ in range(500):
            start = rng.randint(0, 899)
            stop = start + rng.randint(30, 1800)
            obs = sorted(rng.sample(range(start + 1, stop), rng.randint(1, 25)))
            changes = [(t, rng.choice((0, 90, 95, 96, 110)), False) for t in obs]
            prices = {t: p for t, p, _ in changes}
            value = 100
            runs = []
            for t in range(start + 1, stop):
                value = prices.get(t, value)
                if 0 < value <= 95:
                    if runs and runs[-1][1] == t:
                        runs[-1] = (runs[-1][0], t + 1)
                    else:
                        runs.append((t, t + 1))
            self.assertEqual(b.windows(changes, 95, stop), runs)
            probe = series(runs, start, stop)
            for params in b.OPTIONS.values():
                self.assertEqual(b.shared(runs, stop, *params), probe(*params))
            direct = next(
                (
                    t
                    for t in range(start + 300, stop, 300)
                    if any(a <= t < z for a, z in runs)
                ),
                stop,
            )
            self.assertEqual(direct, b.first_tick(runs, stop, 300, offset=start))

    def test_loss_despite_gains(self):
        r = b.Replay()
        for start in (2, 3, 4):
            r.watch(start, 350, [(start + 2, 65)])
        r.watch(7, 365, [(307, 309)])
        record = r.finish(0)["elapsed"]
        self.assertEqual(record["old"]["hits"], b.UNIT)
        self.assertEqual(record["feed60"]["lost"], b.UNIT)
        self.assertEqual(record["feed60"]["gained"], 3 * b.UNIT)
        self.assertEqual(record["plus"]["both"], b.UNIT)
        self.assertEqual(record["plus"]["lost"], 0)

    def test_closure_and_stale_reads(self):
        self.assertEqual(b.shared([(59, 60)], 90, 60, 0, False), (90, 0))
        self.assertEqual(b.shared([(59, 61)], 90, 60, 1, False), (90, 1))
        self.assertEqual(b.shared([(59, 61), (62, 100)], 110, 60, 5, False), (65, 1))
        self.assertEqual(b.shared([(59, 61), (119, 140)], 150, 60, 5, False), (125, 2))
        self.assertEqual(b.shared([(600, 604)], 610, 60, 0, True), (610, 0))
        row = b.minutes([(600, 604)], 540, 610, "guard")
        self.assertEqual(row, b.Result(1, 1, 1))

    def test_replay_and_tampering(self):
        doc = b.load()
        data = b.combine(doc)
        self.assertEqual(data["counts"]["short"], 219)
        self.assertEqual(data["elapsed"]["feed60"]["lost"], b.UNIT)
        self.assertEqual(data["minutes"]["feed60"]["lost"], 0)
        self.assertEqual(data["minutes"]["feed300"]["lost"], 28446)
        self.assertEqual(data["minutes"]["delay5"]["lost"], 374)
        self.assertEqual(data["minutes"]["guard"]["lost"], 0)
        self.assertEqual(data["minutes"]["gap"]["lost"], 521)
        self.assertEqual(
            b.combine(doc, b.MONTHS[1:])["minutes"]["feed300"]["lost"], 3383
        )
        for path in (
            ("source",),
            ("pricebuddy",),
            ("plan",),
            ("unit",),
            ("parts", "nov", "counts", "short"),
            ("parts", "feb", "elapsed", "old", "hits"),
            ("parts", "jan", "minutes", "feed60", "lost"),
            ("parts", "dec", "elapsed", "delay5", "private"),
        ):
            test = deepcopy(doc)
            row = test
            for k in path[:-1]:
                row = row[k]
            row[path[-1]] = False
            with self.assertRaises(ValueError):
                b.verify(test)
