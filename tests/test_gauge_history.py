"""Independent comparison of sample gates, timing labels and paid rows."""

import json
import unittest
from collections import defaultdict
from itertools import product

from optional import gauge_history as g


def reference(rows, draws, mode):
    """Independent item sets and mutable last observations, no bit masks."""
    seen = list(rows[0])
    full, signals = set(), 0
    observed = []
    for day, samples in enumerate(draws):
        if not day % 6:
            spent = False
        prices = rows[day + 1]
        signal = any(
            (
                (prices[i] is not None and prices[i] < seen[i])
                if mode == "decrease"
                else prices[i] != seen[i]
            )
            for i in samples
        )
        trigger = signal and (mode == "unlimited" or not spent)
        if trigger or (mode != "unlimited" and day % 6 == 5 and not spent):
            full.add(day)
            signals += trigger
            spent = True
            samples = range(len(seen))
        for i in samples:
            if mode != "decrease" or prices[i] is not None:
                seen[i] = prices[i]
        observed.append(set(samples))

    hits = clean = in_episode = 0
    additional = []
    for item, base in enumerate(rows[0]):
        for day, price in enumerate(row[item] for row in rows[1:]):
            if price is None or price >= base:
                continue
            if item in observed[day]:
                hits += 1
                clean += rows[day][item] is not None
                if item not in draws[day]:
                    additional.append(day)
            for d in range(day, len(draws)):
                current = rows[d + 1][item]
                if current is None or current >= base:
                    break
                if item in observed[d]:
                    in_episode += 1
                    break
            break
    return (
        sum(map(len, observed)),
        len(full),
        signals,
        len(full - set(additional)),
        len(additional),
        hits,
        clean,
        in_episode,
    )


class GaugeHistoryTests(unittest.TestCase):
    def test_exhaustive_price_gaps_and_reappearances(self):
        draws = [(d % 2,) for d in range(12)]
        masks = [1 << i for (i,) in draws]
        for states in product([None, 80, 100], repeat=6):
            rows = [
                (100, 100),
                *zip(states[:3], states[3:], strict=True),
                (80, 100),
                (80, 100),
                (None, 80),
                (80, 80),
                (80, 80),
                *[(100, 100)] * 4,
            ]
            labels = g.truth(rows)
            for mode in ("decrease", "change", "unlimited"):
                observed = g.sweeps(rows, draws, mode, ())
                self.assertEqual(
                    g.score(labels, 2, masks, *observed), reference(rows, draws, mode)
                )

    def test_only_probed_or_swept_rows_are_visible(self):
        rows = [[100, 100] for _ in range(13)]
        schedule = [(0,)] * 12
        unchanged = g.sweeps(rows, schedule, "change", ())
        self.assertEqual(unchanged, ((1 << 5) | (1 << 11), 0))
        rows[1][1] = 50
        self.assertEqual(g.sweeps(rows, schedule, "change", ()), unchanged)
        # A full refresh reveals the other row, and future choices can then change.
        rows[6][1] = 99
        schedule[6] = (1,)
        self.assertEqual(
            g.sweeps(rows, schedule, "change", ()), ((1 << 5) | (1 << 6), 1)
        )
        rows[7][1] = 99
        self.assertEqual(g.sweeps(rows, schedule, "change", ()), unchanged)

    def test_daily_priority_never_uses_unread_items_or_future_cuts(self):
        order = [[0, 1]] + [[1, 0]] * 11
        rows = [[100, 100] for _ in range(13)]
        rows[1][1] = 80
        self.assertEqual(g.daily_draws(rows, order, 12, ())[1], [1])
        self.assertEqual(g.daily_draws(rows, order, 12, [1])[1], [0])
        self.assertEqual(g.daily_draws(rows, order, 12, [1])[0], [0])
        rows[12][0] = 90
        self.assertEqual(g.daily_draws(rows, order, 12, [1])[1], [0])

    def test_deeper_threshold_and_first_run_cutoff(self):
        rows = [(100, 101), (99, 91), (90, 90), (None, 88), (90, 88)]
        self.assertEqual(g.truth(rows)[2], [3, 3, 2, 2])
        self.assertEqual(g.truth(rows, deep=True)[0], [0, 3, 0, 0])
        self.assertEqual(g.truth(rows, deep=True)[2], [0, 3, 2, 2])

    def test_training_scores_and_tie_breaks(self):
        stats = defaultdict(lambda: [0] * (3 + g.STEPS))
        rows = [(100, 100, 100), (90, 100, 100), (90, 100, 90)]
        g.learn(stats, [2, 3, 9], rows, g.truth(rows)[0])
        self.assertEqual(g.rank([9, 3, 8, 2], g.rates(stats, 1)), [3, 0, 2, 1])
        self.assertEqual(g.rank([9, 3, 2], g.rates(stats, 3)), [2, 1, 0])
        self.assertEqual(g.calendar([1] * 12), [1, 7])

    def test_no_duplicate_reads_and_fixed_random_prefix(self):
        ids = list(range(17))
        models = [(0, {}), (0, {})]
        draws = {
            (k, name, t): seq
            for k, name, t, seq, _ in g.samples(ids, models, "period", 12)
        }
        for (k, name, t), seq in draws.items():
            self.assertTrue(all(len(d) == len(set(d)) for d in seq))
            wanted = 12 * k + (2 * (17 - k) if name.startswith("spread") else 0)
            self.assertEqual(sum(map(len, seq)), wanted)
            if name in g.RANDOM:
                self.assertEqual(seq, [row[:k] for row in draws[4, name, t]])
        self.assertEqual(draws[2, "random_fixed", 0][0], draws[2, "random_daily", 0][0])

    def test_two_month_budgets_and_results(self):
        report = json.loads(g.OUT.read_text())
        g.check(report)
        tables = [monthly["2"] for monthly in report["results"].values()]
        self.assertEqual(sum(t["prior_change"][0][0] for t in tables), 168482)
        self.assertEqual(sum(t["prior_change"][0][5] for t in tables), 9045)
        self.assertEqual(sum(t["calendar"][0][5] for t in tables), 9146)
        self.assertEqual(set(report["training"]) & set(report["results"]), set())
        tables[0]["cycle_probes"][0][0] += 1
        with self.assertRaises(ValueError):
            g.check(report)
