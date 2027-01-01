"""Check censoring, opportunity selection, reserves and aggregate consistency."""

import unittest
from copy import deepcopy
from itertools import product

from optional import catch_renew_honour_cost as c
from optional import catch_renew_honour_cost_buffer as buffer


class DailyStudy(unittest.TestCase):
    def test_exact_dates(self):
        self.assertIsNone(c.known_at([500, -1, 300], 2))
        self.assertIsNone(c.known_at([100, 0], 1))
        self.assertIsNone(c.known_at([100, 100], 1))
        self.assertIsNone(c.known_at([100, 110], 1))
        self.assertEqual(c.known_at([500, 300], 1), (200, c.feature(300, 200, False)))
        self.assertEqual(
            c.known_at([300, 500, 300], 2), (200, c.feature(300, 200, True))
        )

    def test_peak_not_sum_or_endpoint(self):
        d = dict(zip(c.METRICS, c.evaluate([500, 300, 350, 800, 290], 1), strict=True))
        self.assertEqual((d["up"], d["last_up"], d["hidden"]), (1, 0, 1))
        self.assertEqual((d["cost"], d["extra"], d["next_cost"]), (500, 300, 50))
        plateau = dict(
            zip(c.METRICS, c.evaluate([500, 300, 500, 500, 500], 1), strict=True)
        )
        self.assertEqual(
            (plateau["cost"], plateau["over"], plateau["extra"]), (200, 0, 0)
        )

    def test_incomplete(self):
        d = dict(zip(c.METRICS, c.evaluate([500, 300, 350, -1, 800], 1), strict=True))
        self.assertEqual((d["known"], d["up"], d["cost"]), (0, 0, 0))
        self.assertEqual((d["next"], d["next_up"], d["next_cost"]), (1, 1, 50))

    def test_no_future_data(self):
        means = c.model({"1-1-0": [20, 10]})
        shop = {
            1: [400, 380, 300, 300, 300, 300],
            2: [500, 250, 80, 0, -1, 0],
            3: [900, 300, 180, 0, 0, 0],
        }
        baseline = c.select(9, 2, c.market(shop)[2], means)
        for suffix in ([-1, -1, -1], [100000, 0, 0], [300, 300, 300]):
            modified = {s: p[:3] + suffix for s, p in shop.items()}
            self.assertEqual(c.select(9, 2, c.market(modified)[2], means), baseline)

    def test_count_and_retention(self):
        for n in range(1, 8):
            keys = list(range(n))
            for d in product((1, 2, 15), repeat=n):
                drops = dict(enumerate(d))
                selected = c.retain(keys, drops)
                self.assertEqual(len(set(selected)), (n + 1) // 2)
                self.assertGreaterEqual(2 * sum(drops[j] for j in selected), sum(d))

    def test_concentration(self):
        self.assertEqual(c.concentration([[150, 2], [15, 4], [0, 10]], 10), (2, 300))
        self.assertEqual(c.concentration([[150, 2], [15, 4], [0, 10]], 20), (4, 330))

    def test_archived(self):
        d = c.verified()
        self.assertEqual(c.totals(d["2025"]["observed"])["all"]["hidden"], 10334)
        for change in ("cost", "known", "selected", "up", "hidden"):
            attack = deepcopy(d)
            attack["2024"]["observed"]["months"]["10"]["all"][change] += 1
            with self.assertRaises(ValueError):
                c.validate(attack)


class Reserves(unittest.TestCase):
    def test_rank(self):
        self.assertEqual(buffer.quantile(range(100), 99), 99)
        self.assertEqual(buffer.quantile(range(1, 201), 95), 191)
        with self.assertRaises(ValueError):
            buffer.quantile([1], 99)

    def test_unseen_or_sparse(self):
        fit = {
            "all": {"quantiles": {"95": [4, 1], "99": [9, 2]}},
            "rare": {"n": 1, "quantiles": {}},
        }
        a = buffer.reserves(fit, 2, "rare")
        self.assertEqual(a, buffer.reserves(fit, 2, "unknown"))
        self.assertEqual((a["bucket_95"], a["bucket_add_99"]), (4, 4))

    def test_verify(self):
        d = buffer.verified()
        n, scores = buffer.totals(d)
        self.assertEqual((n["offers"], n["known"]), (211183, 153081))
        self.assertEqual(scores["bucket_add_99"]["short"], 999)
        d["months"]["07"]["methods"]["global_95"]["reserved"] += 1
        with self.assertRaises(ValueError):
            buffer.validate(d)

    def test_incomplete_still_funded(self):
        prices = [-1] * 92
        prices[0:5] = [100, 70, -1, 70, 70]
        fit = {"all": {"quantiles": {"95": [4, 1], "99": [9, 2]}}}
        result = buffer.score({(2, 3): prices}, fit)["07"]
        self.assertEqual(result["base"]["known"], 0)
        self.assertEqual(result["methods"]["markdown"]["reserved"], 30)
        self.assertEqual(result["methods"]["markdown"]["known_reserved"], 0)
