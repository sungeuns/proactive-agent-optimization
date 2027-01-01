"""Offline checks of timed anonymous Store API fresh-cart repetitions."""

import unittest
from copy import deepcopy

from optional import catch_renew_quotepulse_load as load


class QuotePulseSerial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load.frozen()
        cls.results = load.report(cls.data)

    def test_independent_prices_and_marks(self):
        truth = [289000, 277001, 277001, 289000, 277001, 277002, 277002, 277001]
        self.assertEqual(self.results["truth"], truth)
        self.assertEqual(self.results["carts"], 2176)
        self.assertEqual(self.results["responses"], 8704)
        for run in self.data:
            for i, parts in enumerate(run["rows"]):
                serial = [r for part in parts for r in part["individual"]]
                for j, cap in enumerate(run["caps"]):
                    mark = "0"
                    if truth[i] <= cap:
                        mark = "2" if i and cap < truth[i - 1] else "1"
                    self.assertEqual(serial[j][1:], [truth[i], mark, 2, 2])
                    for part in parts:
                        self.assertEqual(part["shared"]["marks"][j], mark)
                        self.assertEqual(part["shared"]["amount"], truth[i])

    def test_work_and_exact_hits(self):
        for n, due in ((1, 3), (8, 12), (64, 96), (128, 192)):
            methods = self.results[str(n)]["methods"]
            for key, carts in (
                ("serial", n * 8),
                ("shared", 8),
                ("rule", 6),
                ("rule_all", 3),
            ):
                row = methods[key]
                self.assertEqual(row["hit"], due)
                self.assertEqual(row["false"] + row["miss"] + row["price_errors"], 0)
                self.assertEqual(row["carts"], carts)
                self.assertEqual(row["responses"], 4 * carts)

    def test_label_changes_are_neither_necessary_nor_sufficient(self):
        row = self.results["128"]["methods"]
        self.assertEqual(row["last"]["carts"], 4)
        self.assertEqual(row["last"]["hit"], 80)
        self.assertEqual(row["last"]["false"], 0)
        self.assertEqual(row["last"]["miss"], 112)
        self.assertEqual(row["last"]["over_budget"], 112)
        self.assertEqual(row["all"]["carts"], 2)
        self.assertEqual(row["all"]["hit"], 80)
        self.assertEqual(row["all"]["false"], 80)
        self.assertEqual(row["label"]["carts"], 0)
        self.assertEqual(row["label"]["false"], 80)
        series, count = load.cached(self.data[0]["rows"], "last")
        self.assertEqual(count, 4)
        self.assertEqual(series, [289000] + [277001] * 5 + [277002] * 2)
        with self.assertRaises(ValueError):
            load.cached(self.data[0]["rows"], "missing")

    def test_wrong_amount_still_wrong_even_if_both_inside(self):
        result = load.compare([111, 99], [111, 100], [100], 2)
        self.assertEqual(result["hit"], 0)
        self.assertEqual(result["false"], 1)
        self.assertEqual(result["miss"], 1)
        self.assertEqual(result["missed_budget"] + result["over_budget"], 0)

    def test_prefix_and_timing_order(self):
        for j, m in enumerate((1, 8, 64, 128)):
            for run, measured in zip(
                self.data, self.results[str(m)]["runs"], strict=True
            ):
                ns = cost = 0
                for parts in run["rows"]:
                    ns += sum([r[0] for p in parts for r in p["individual"]][:m])
                    cost += sum(p["shared"]["ns"][j] for p in parts)
                    self.assertEqual(sum(p["first"] for p in parts), 2)
                self.assertEqual(measured["serial_ms"], round(ns / 1e6, 3))
                self.assertEqual(measured["shared_ms"], round(cost / 4e6, 3))
                self.assertEqual(measured["ratio"], round(ns * 4 / cost, 3))
        with self.assertRaises(ValueError):
            load.check(self.data[1], False)

    def test_reject_changed_observations(self):
        for key, value in (
            ("marks", "0" * 128),
            ("amount", 277000),
            ("counts", [1, 2]),
            ("ns", [1, 3, 2, 4]),
        ):
            changed = deepcopy(self.data[0])
            changed["rows"][1][0]["shared"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                load.check(changed)
        for idx, value in enumerate((0, 111, "x", 3, 0)):
            changed = deepcopy(self.data[0])
            changed["rows"][-1][-1]["individual"][-1][idx] = value
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                load.check(changed)

    def test_original_pilot_is_separate(self):
        first = load.pilot()
        self.assertEqual(first["collected_carts"], 1088)
        self.assertEqual(first["response_count"], 4352)
        self.assertEqual(first["128"]["methods"], self.results["128"]["methods"])
