"""Check historical WebSub cost arithmetic without external subscriptions or archives."""

import json
import unittest

from optional import sub_cost as lab


class SubCostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(lab.OUT.read_bytes())
        cls.series = {
            1: [(0, 100), (1, 87)],
            257: [(0, 100), (2, 90)],
            2: [(0, 100), (1, 110), (2, 102)],
        }
        cls.idx = lab.index(cls.series)

    def test_one_subscriber_vs_shared_interest(self):
        out = {
            k: lab.cost(lab.batches(self.idx, self.series, [1], k), k, 8)
            for k in lab.ARCH
        }
        direct = out["direct"]
        self.assertEqual((direct["subscriptions"], direct["registrations"]), (8, 40))
        self.assertEqual(direct["controls"], 8 * (5 * 3 + 2))
        self.assertEqual(direct["callbacks"], 8)
        self.assertEqual(out["item"]["delta_bytes"] * 8, direct["delta_bytes"])
        self.assertEqual(out["bucket"]["irrelevant_changes"], 1)
        self.assertEqual(out["store"]["irrelevant_changes"], 3)
        self.assertEqual(out["store"]["no_match"], 1)
        self.assertEqual(out["store"]["full_rows"], 6)
        self.assertEqual(out["store"]["changed_rows"], 4)
        for r in out.values():
            self.assertEqual(r["matching_watch_events"], 8)

    def test_short_and_expired_leases(self):
        d = lab.DAY
        self.assertEqual(
            lab.schedule(10, "return", 1), (5, 1, 1, 15 * d, 15 * d, 14 * d)
        )
        self.assertEqual(
            lab.schedule(10, "return", 11), (4, 1, 0, 18 * d, 25 * d, 14 * d)
        )
        self.assertEqual(
            lab.schedule(10, "ignore", 11), (2, 0, 0, 18 * d, 35 * d, 14 * d)
        )
        self.assertEqual(
            lab.schedule(10, "detach", 11), (4, 2, 0, 14 * d, 25 * d, 14 * d)
        )

    def test_retry_never_crosses_expiry(self):
        d = lab.DAY
        batch = (
            [
                (15 * d, 1, 2, 2, 1),
                (18 * d - 100, 1, 2, 1, 0),
                (18 * d, 1, 2, 1, 1),
                (25 * d, 1, 2, 1, 1),
            ],
            (1, 2),
        )
        back = lab.cost(batch, "store", policy="return")
        self.assertEqual(back["failed"], 3)
        self.assertEqual(back["callbacks"], 4)
        self.assertEqual(back["matching_watch_events"], 1)
        ignored = lab.cost(batch, "store", policy="ignore")
        self.assertEqual(ignored["matching_watch_events"], 0)
        retained = lab.cost(batch, "store", policy="retain")
        self.assertEqual(retained["matching_watch_events"], 3)
        self.assertEqual(retained["local_routes"], 1)

    def test_expired_opportunities_and_zero_price(self):
        d = lab.DAY
        prices = {
            1: [
                (0, 100),
                (14 * d, 95),
                (15 * d, 90),
                (20 * d, 96),
                (24 * d, 94),
                (26 * d, 0),
                (27 * d, 80),
            ]
        }
        interval = lab.opportunities(prices, [1], 11)
        self.assertEqual(
            (interval["total"], interval["paused"], interval["ended"]), (3, 2, 1)
        )
        self.assertEqual(
            (interval["recoverable"], interval["no_later_update"], interval["later"]),
            (1, 1, 1),
        )
        self.assertEqual(interval["mean_delay_seconds"], d)

    def test_historical_costs_and_break_even(self):
        self.assertEqual(
            (self.result["catalog"], self.result["events"]), (176865, 207580)
        )
        for g in self.result["groups"]:
            by = g["by"]
            self.assertEqual(by["direct"]["subscriptions"], g["distinct"] * g["copies"])
            self.assertEqual(by["store"]["subscriptions"], 1)
            self.assertEqual(
                by["item"]["delta_bytes"] * g["copies"], by["direct"]["delta_bytes"]
            )
            for stats in by.values():
                self.assertEqual(
                    stats["matching_watch_events"], by["direct"]["callbacks"]
                )
                self.assertEqual(
                    stats["requests"], stats["controls"] + stats["callbacks"]
                )
                self.assertEqual(
                    stats["delta_bytes"],
                    1024 * stats["requests"]
                    + 256 * (stats["changed_rows"] + stats["initial_and_refresh_rows"]),
                )
                self.assertGreaterEqual(stats["full_bytes"], stats["delta_bytes"])
                self.assertLessEqual(stats["slow_delta"], stats["slow_full"])
            for key, threshold in self.result["crossing"][str(g["copies"])][0].items():
                self.assertEqual(
                    by["direct"][key] > by["store"][key],
                    threshold is not None and g["distinct"] >= threshold,
                )

    def test_pause_denominators(self):
        p = self.result["pause"]["11"]
        trial = p["opportunities"]
        self.assertEqual(trial["paused"], trial["ended"] + trial["recoverable"])
        self.assertEqual(trial["no_later_update"], 335)
        self.assertEqual(trial["later"], 2240)
        self.assertEqual(p["policies"]["return"]["store"]["failed"], 14)
