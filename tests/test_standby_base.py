"""Replay the two-store PHP baseline without needing PHP, a database or a socket."""

import copy
import json
import unittest
from hashlib import sha256
from itertools import permutations
from statistics import median

from optional import standby_base as lab
from tools.sale_times import Invalid

PIN = "a19179a73bc0961c1c3db5eccfb7f17b9c08005bff8bc754169617501de54ffd"
METHODS = ("off", "file", "shared")
# Each row is (step, special shipping, delivered totals in gain/price/late/restock order).
TRACK = [
    (0, 301, [10001, 10001, 10002, 10001]),
    (1, 300, [10000, 10001, 10001, None]),
    (2, 299, [9999, 10000, 10000, 9999]),
    (8, 0, [9700, 10001, 9701, None]),
    (13, 301, [9802, 10001, 9302, 9802]),
    (14, 301, [10001, 10001, 10002, 10001]),
]


class StandbyBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = lab.OUT.read_bytes()
        cls.pin = sha256(raw).hexdigest()
        cls.data = json.loads(raw)

    def test_original_counts_order_and_three_way_cart_equivalence(self):
        self.assertEqual(self.pin, PIN)
        self.assertEqual(self.data["plan"], sha256(lab.PLAN.read_bytes()).hexdigest())
        accepted = denied = 0
        for shop, numbers, direction in zip(
            self.data["stores"],
            [[34, 35, 36, 38], [40, 41, 37, 39]],
            [1, -1],
            strict=True,
        ):
            self.assertEqual(shop["orders"], 0)
            self.assertGreater(shop["filesBefore"]["count"], 0)
            self.assertEqual(shop["startup"]["versions"], shop["versions"])
            orders = list(permutations(METHODS))[::direction]
            for (step, trials, _), (index, special, totals), order in zip(
                shop["steps"], TRACK, orders, strict=True
            ):
                self.assertEqual(step, index)
                self.assertEqual(tuple(trial[0] for trial in trials), order)
                expected = []
                for number, total, fee in zip(
                    numbers, totals, [special, 301, special, special], strict=True
                ):
                    sku = f"X{number}"
                    if total is None:
                        expected.append(
                            {
                                "rows": [[sku, None, None, None]],
                                "rejected": [
                                    [sku, 400, "woocommerce_rest_product_out_of_stock"]
                                ],
                            }
                        )
                    else:
                        expected.append(
                            {
                                "rows": [[sku, str(total - fee), str(total), str(fee)]],
                                "rejected": [],
                            }
                        )
                for _, solo, group in trials:
                    self.assertEqual([x[2] for x in solo], expected[:1])
                    self.assertEqual([x[2] for x in group], expected)
                    for _, _, cart in solo + group:
                        if cart["rejected"]:
                            denied += 1
                        else:
                            accepted += 1
        self.assertEqual((accepted, denied), (168, 12))

    def test_measure_first_start_through_last_response_and_include_startup(self):
        summary = lab.check(self.data)
        for method in METHODS:
            durations = {"solo": [], "four": []}
            for j, shop in enumerate(self.data["stores"]):
                cumulative = shop["startup"]["ms"] if method == "shared" else 0
                for _, trials, _ in shop["steps"]:
                    _, solo, group = next(t for t in trials if t[0] == method)
                    for name, calls in (("solo", solo), ("four", group)):
                        start, end, _ = zip(*calls, strict=True)
                        self.assertLess(max(start), min(end))
                        ms = (max(end) - min(start)) / 1e6
                        durations[name].append(ms)
                        cumulative += ms
                self.assertEqual(
                    round(cumulative, 3), summary["cumulativeMsByShop"][method][j]
                )
            for name, elapsed in durations.items():
                self.assertEqual(len(elapsed), 12)
                self.assertEqual(
                    summary["medianMaxMs"][name][method],
                    [round(median(elapsed), 3), round(max(elapsed), 3)],
                )

    def test_cold_penalty_and_shared_memory_report(self):
        summary = lab.check(self.data)
        self.assertEqual(summary["sharedStartupMs"], [990.861, 967.773])
        self.assertEqual(summary["sharedCacheBytes"], [[240344800, 282099008]] * 2)
        for name in ("solo", "four"):
            pairs = summary["paired"][name]
            self.assertEqual((pairs["sharedFaster"], pairs["pairs"]), (10, 12))
            self.assertTrue(all(ms < 0 for ms in pairs["firstFileMinusSharedMs"]))
        sums = summary["cumulativeMsByShop"]
        for file, shared in zip(sums["file"], sums["shared"], strict=True):
            self.assertLess(file, shared)

    def test_reject_old_price_stock_and_missing_cache_activity(self):
        for fault in ("price", "stock", "hits", "orders", "time"):
            with self.subTest(fault=fault), self.assertRaises(Invalid):
                data = copy.deepcopy(self.data)
                store = data["stores"][0]
                _, trials, parents = store["steps"][1]
                _, solo, group = next(t for t in trials if t[0] == "shared")
                if fault == "price":
                    solo[0][2]["rows"][0][2] = "10001"
                elif fault == "stock":
                    group[3][2] = store["steps"][0][1][0][2][3][2]
                elif fault == "hits":
                    parents[0]["hits"] = 0
                elif fault == "time":
                    group[1][0] = group[1][1]
                else:
                    store["orders"] = 1
                lab.check(data)

    def test_pool_requires_private_fixture(self):
        with self.assertRaises(Invalid), lab.shared_pool({}):
            self.fail("Unexpected parent outside disposable fixture")
