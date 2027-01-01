"""Independent accounting checks without access to the electronics archive."""

import unittest
from fractions import Fraction
from itertools import product

from optional import booth_transfer as study


class BoothTransfer(unittest.TestCase):
    def test_one_receipt_retires_only_the_confirmed_sku(self):
        users = [[(1, 2500, 3000), (2, 2400, 3000)], [(1, 2500, 3000)]]
        daily = [{1: 3000, 2: 3000}] * 10
        slots = [{1: 2400, 2: 2500}, {1: 2400, 2: 2300}, {1: 2200, 2: 2300}]
        for c in study.sample(users, daily, slots, set()).values():
            self.assertEqual((c["posts"], c["attempts"], c["bundles"]), (6, 9, 6))
            self.assertEqual(
                (c["reads"], c["retained"], c["after_first"], c["receipts"]),
                (3, 4, 3, 3),
            )
            self.assertEqual((c["first"], c["second"], c["false_misses"]), (3, 3, 3))
            self.assertEqual(c["carts"], 2)

    def test_delayed_success_failed_learner_reuse_and_missing_observations(self):
        slots = [{1: 2300, 2: 2300}, {}, {1: 2300, 2: 2300}, {1: 2200}]
        c = study.sample(
            [[(1, 2300, 3000), (2, 2300, 3000)]],
            [{1: 3000, 2: 3000}] * 10,
            slots,
            set(),
        )["five2"]
        self.assertEqual(
            (c["reads"], c["learn"], c["first"], c["second"]), (4, 2, 1, 0)
        )
        self.assertEqual(
            (c["receipts"], c["after_first"], c["false_misses"]), (1, 3, 0)
        )

    def test_sale_week_boundaries_and_rounding(self):
        prices = [{1: 2101, 2: 0}] * 68
        path = study.adjust(prices, 5)
        self.assertEqual(
            [path[t][1] for t in (27, 28, 55, 56)], [2101, 1995, 1995, 2101]
        )
        self.assertEqual(path[28][2], 0)
        self.assertEqual(prices[28][1], 2101)

    def test_reconcile_both_endpoints_and_mixed_unsupported_fraction(self):
        d = study.load()
        previous = study.sieve.load()
        stow = study.old.load()
        for markdown, rate, rule in product((0, 10), study.RATES, study.RULES):
            scene = "observed" if not markdown else "markdown"
            c = study.totals(d, markdown, rate, rule)
            baseline, _ = study.old.totals(stow, scene, rate)
            _, watch, policies = study.sieve.totals(previous, scene, rate, rule)
            ref = study.sieve.costs(baseline, watch, policies)
            old = study.costs(c, "keep", 1)
            self.assertEqual(
                (old["poll"], old["publish"]), (ref["poll"], ref["sku_shipping"])
            )
            for mode in study.RETIREMENTS:
                for f in (Fraction(0), Fraction(1, 10), Fraction(1, 4), Fraction(1)):
                    value = study.costs(c, mode, f)
                    quote = 1 - f + 3 * f
                    wire = watch["bundles"] if mode == "keep" else c["after_first"]
                    if mode == "separate":
                        wire += c["receipts"]
                    base = baseline["users"] + quote * baseline["eligible"]
                    self.assertEqual(
                        value["poll"],
                        base + baseline["read_bundles"] + quote * baseline["learn"],
                    )
                    self.assertEqual(
                        value["publish"],
                        base + wire + quote * policies["sku_shipping"]["carts"],
                    )

    def test_break_even_each_window_including_free_learning(self):
        d = study.load()
        for date, md, rate, rule in product(
            d["windows"], study.MARKDOWNS, study.RATES, study.RULES
        ):
            c = study.totals(d, md, rate, rule, date)
            for mode in study.RETIREMENTS:
                value = study.costs(c, mode)
                limit = value["max_fallback"]
                if limit is None:
                    self.assertLess(value["poll"], 10 * value["publish"])
                    self.assertIsNone(value["extra"])
                else:
                    self.assertGreaterEqual(study.costs(c, mode, limit)["slack"], 0)
                    if limit < 1:
                        self.assertLess(
                            study.costs(c, mode, (1 + limit) / 2)["slack"], 0
                        )
                    for k, multiplier in (("common", 9), ("extra", 10)):
                        self.assertIn(
                            value["slack"] - value[k] * multiplier, range(multiplier)
                        )
            self.assertGreaterEqual(
                study.costs(c, "inline", 0.1, free_learning=True)["slack"], 0
            )

    def test_primary_period_gates_and_false_receipts(self):
        d = study.load()
        for rate, passes, hits in ((10, [3, 5, 2], 390), (100, [4, 5, 4], 3987)):
            windows = [study.totals(d, rate=rate, date=t) for t in d["windows"]]
            self.assertEqual(sum(c["false_misses"] for c in windows), hits)
            self.assertEqual(
                [
                    sum(study.costs(c, m)["slack"] >= 0 for c in windows)
                    for m in study.RETIREMENTS
                ],
                passes,
            )
        with self.assertRaises(ValueError):
            study.costs(study.totals(d), fallback=1.01)
