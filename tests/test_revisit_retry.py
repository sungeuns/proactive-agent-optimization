import json
import unittest

from optional import revisit_retry as retry


class Retry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(retry.REPORT.read_bytes())

    def test_replay(self):
        self.assertEqual(retry.replay(), self.report)
        self.assertEqual(self.report["totals"]["11"]["recovered"], 100000)
        self.assertEqual(self.report["totals"]["13"]["with_fee"], 101700)

    def test_check_each_tick(self):
        for name, ticks in retry.SCHEDULES.items():
            schedule = [t * 1000 for t in ticks]
            self.assertEqual(ticks, sorted(set(ticks)))
            self.assertEqual(ticks[0], 0)
            for a in range(1, 60):
                for b in range(a + 1, 61):
                    checks = 0
                    delay = None
                    for t in schedule:
                        if t >= 1000 * b:
                            break
                        checks += 1
                        if t >= 1000 * a and t + retry.LAG < 1000 * b:
                            delay = t + retry.LAG - 1000 * a
                            break
                    self.assertEqual(
                        retry.outcome(schedule, a * 1000, b * 1000),
                        (checks, delay),
                        name,
                    )

    def test_boundary(self):
        schedule = [0, 59000]
        self.assertEqual(retry.outcome(schedule, 59000, 60000), (2, 200))
        self.assertEqual(retry.outcome(schedule, 59000, 59200), (2, None))
        self.assertEqual(retry.outcome(schedule, 59001, 60000), (2, None))
        self.assertEqual(retry.outcome(schedule, 59000, 59201), (2, 200))
        self.assertEqual(retry.outcome(schedule, 58000, 59000), (1, None))

    def test_cost_and_misses(self):
        for p in self.report["policies"].values():
            self.assertFalse(p["final_half_second_hit"])
            self.assertEqual(p["no_recovery_carts"], len(p["seconds"]) * 2)
            self.assertEqual(p["one_second_offset"]["windows"], 590)
            self.assertEqual(p["unknown_end"]["windows"], 1770)
            self.assertEqual(
                p["one_second_offset"]["hits"], 8 * p["one_second"]["hits"]
            )
        policies = self.report["policies"]
        self.assertEqual(policies["skip"]["unknown_end"]["hits"], 0)
        self.assertEqual(policies["second"]["unknown_end"]["hits"], 1770)
        for name, n in [("ten_last", 1509), ("last_only", 59), ("doubling", 1237)]:
            self.assertEqual(policies[name]["unchanged_until_60"]["hits"], 59)
            self.assertEqual(policies[name]["unknown_end"]["hits"], n)

    def test_integer_window_bound(self):
        for name, ticks in retry.SCHEDULES.items():
            # Each length-d gap hides at most every interval with endpoints inside that gap.
            gaps = [b - a for a, b in zip(ticks, ticks[1:] + [60], strict=True)]
            missed = sum(d * (d - 1) // 2 for d in gaps)
            self.assertEqual(
                self.report["policies"][name]["unknown_end"]["missed"], missed
            )
            if name == "balanced":
                self.assertEqual(max(gaps) - min(gaps), 1)
                self.assertEqual(1770 - missed, 1542)
            if name == "ten_last":
                self.assertEqual(max(gaps[:-1]) - min(gaps[:-1]), 1)
                self.assertEqual(gaps[-1], 1)
