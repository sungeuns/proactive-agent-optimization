"""Check fast and late returns independently from the seller recording verifier."""

import json
import unittest

from optional import catch_renew_rejoin_timing as timing
from optional.catch_renew_rejoin_timing import Result, Update


class RejoinTiming(unittest.TestCase):
    def test_strict_decision_and_expiry_boundaries(self):
        updates = [Update(3000, 5000)]
        self.assertEqual(timing.read(updates, 4199, 250), Result(1, True))
        self.assertEqual(timing.read(updates, 4200, 250), Result(1))
        self.assertEqual(timing.read(updates, 2999, 250), Result(1))
        self.assertIsNone(timing.signal(updates, "future", 3000, 100))
        self.assertEqual(timing.signal(updates, "dated", 4899, 100), 4999)
        self.assertIsNone(timing.signal(updates, "dated", 4900, 100))
        self.assertIsNone(timing.signal(updates, "rewind", 7900, 100))

    def test_cancellation_is_not_natural_expiry(self):
        updates = [Update(1000, 6000), Update(1600, None)]
        self.assertEqual(timing.read(updates, 1349, 250), Result(1, True))
        self.assertEqual(timing.read(updates, 1350, 250), Result(1, stale=True))
        self.assertEqual(timing.read(updates, 1600, 250), Result(1))
        self.assertIsNone(timing.signal(updates, "last", 1600, 0))
        self.assertEqual(timing.signal(updates, "rewind", 1600, 0), 1600)

    def test_later_sale_is_a_synthetic_counterexample_only(self):
        # The measured Sift traces contain no second eligible sale.
        updates = [Update(1000, 3000), Update(4400, 7400)]
        _, results = timing.evaluate(updates, 3100)
        self.assertEqual(results["last"], Result(1))
        self.assertEqual(results["dated"], Result(1, True))
        self.assertEqual(results["future"], Result(1, True))
        self.assertEqual(results["rewind"], Result(1))

    def test_single_eligible_interval_formula(self):
        traces = timing.records()
        periods = 0
        for name, (active, updates) in traces.items():
            if name.startswith("silent/"):
                continue
            self.assertTrue(active)
            (sale,) = [u for u in updates if u.end is not None]
            for t in timing.RETURNS:
                periods += 1
                direct, out = timing.evaluate(updates, t)
                until = sale.end - 800
                now = sale.sent <= t < until
                self.assertEqual(direct.timely, now)
                self.assertEqual(
                    out["poll"].timely, now or sale.sent <= t + 2000 < until
                )
                self.assertEqual(
                    out["future"].timely, t < sale.sent and sale.sent + 100 < until
                )
                for method in ("last", "rewind", "dated"):
                    self.assertEqual(
                        out[method].timely, max(sale.sent, t) + 100 < until
                    )
                self.assertEqual(
                    out["dated"].reads, int(max(sale.sent, t) + 100 < sale.end)
                )
        self.assertEqual(periods, 1920)

    def test_replay_and_control_counts(self):
        report = timing.digest()
        self.assertEqual(json.loads(timing.OUT.read_bytes()), report)
        self.assertEqual(len(report["sensitivity"]), 10)
        main = report["main"]
        self.assertEqual(main["timely"], [488, 1244, 1464, 1464, 1464])
        self.assertEqual(main["cancel"]["during"], [10, 0, 5, 5, 5])
        self.assertEqual(main["strictControlReads"]["silent/withdraw"], [0] * 5)
        for row in [main, *report["sensitivity"]]:
            self.assertEqual(sum(row["immediateVsFuture"].values()), 1920)
            self.assertEqual(len(set(row["timely"][2:])), 1)
            self.assertLessEqual(row["priceReads"][-1], row["priceReads"][-2])
