import json
import unittest
from collections import Counter, defaultdict

from optional import catch_renew_pool_data as trial


class PublicPoolReplay(unittest.TestCase):
    def test_all_rotations_against_direct_loop(self):
        for start in (1, 29, 59, 60, 61, 71999, 86339, 86340, 86399):
            for span in (1, 10, 11, 59, 60, 61, 70, 71, 130, 131, 1800, 86400):
                end = min(start + span, 86400)
                for n in (1, 2, 10, 30, 62):
                    first = start // 60 + 1
                    waits = [
                        next(t for t in range(first, first + n) if t % n == slot) * 60
                        + 10
                        - start
                        for slot in range(n)
                    ]
                    self.assertEqual(
                        trial.clocks(start, end, n),
                        (min(waits), sum(start + delay < end for delay in waits)),
                    )

    def test_bootstrap_ties_and_last_minute(self):
        times = [
            -86400,
            -86399,
            -86340,
            -2,
            0,
            1,
            59,
            60,
            61,
            86339,
            86340,
            86400,
            86401,
        ]
        self.assertEqual(
            trial.slots(times, {-86400, 0}), {-86400: {1, 2}, 0: {1, 2, 1439}}
        )

    def test_unwatched_rows_and_mixed_offsets(self):
        stats = Counter()
        phases = defaultdict(Counter)
        daily = trial.Daily(
            active=2,
            selected=2,
            revisions=Counter({1: 3, 8: 1}),
            cuts=[(60, 131), (6000, 8000)],
        )
        trial.record(daily, 5, stats, phases)
        result = trial.finish(stats, phases)
        self.assertEqual(result["publicRows"], 5 + 3 + 1)
        self.assertEqual(result["fullRows"], 15)
        self.assertEqual(result["subsetRows"], 4)
        self.assertEqual(result["rotatingMicro"], 1_500_000)
        self.assertEqual(result["briefRotatingMicro"], 500_000)
        self.assertEqual(result["rotatingWaitMicro"], 200_000_000)
        self.assertEqual(result["publicGets"], 1440)
        self.assertEqual(result["itemGets"], 2880)

    def test_strict_break_even(self):
        stats = Counter()
        trial.record(trial.Daily(active=2), 720, stats, defaultdict(Counter))
        self.assertEqual(stats["deltaWins32"], 0)
        self.assertEqual(stats["deltaWins192"], 1)

    def test_frozen_sources_and_counts(self):
        raw = trial.OUT.read_bytes()
        self.assertEqual(trial.digest(raw), trial.PIN)
        data = json.loads(raw)
        trial.validate(data)
        total = data["total"]["all"]
        self.assertEqual(total["watches"], 3_959_417)
        self.assertEqual(total["first"], 105_472)
        data["years"]["2025"]["strata"]["one"]["confirmed"] += 1
        with self.assertRaises(ValueError):
            trial.validate(data)
