"""Sanity checks for regional demand, price windows, and precheck accounting."""

import copy
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_crossing_cost as trial


def flags(v):
    return (v,) * len(trial.COHORTS)


class PublicQuote(unittest.TestCase):
    def test_observed_and_exact_are_separate(self):
        values = [-1] * trial.DAYS
        values[0], values[3], values[7], values[8], values[13] = 100, 110, 100, 114, 98
        observed, exact = trial.windows(2, {9: values})
        self.assertEqual(observed[0], exact[0])
        self.assertEqual(set(observed[0][1]), {9})
        self.assertEqual(observed[1][0], 1)
        self.assertEqual(exact[1][0], 0)
        self.assertEqual(observed[2][0], 0)
        self.assertEqual(len(exact), 13)

    def test_price_is_integer_and_contradictions_remove_pair(self):
        self.assertEqual(trial.cents(b"8.9"), 890)
        self.assertEqual(trial.cents(b"8.9000"), 890)
        self.assertEqual(trial.cents(b"0.01"), 1)
        for bad in (b"8.999", b"-1", b"1,000", b"1e3"):
            with self.assertRaises(ValueError):
                trial.cents(bad)
        with tempfile.TemporaryDirectory() as tmp:
            for month in ("10", "11", "12"):
                p = Path(tmp) / f"pricecatcher_2024-{month}.csv"
                a = f"2024-{month}-01,20,1,0.9\n"
                b = f"2024-{month}-02,20,2,1.01\n"
                p.write_text(
                    "date,premise_code,item_code,price\n"
                    + a
                    + a
                    + b
                    + ("2024-12-02,20,2,1.03\n" if month == "12" else "")
                )
            panel, info = trial.read(Path(tmp))
            self.assertEqual(list(panel[20]), [1])
            self.assertEqual(sum(s["duplicates"] for s in info["sources"]), 3)
            self.assertEqual(info["excluded_pairs"], 1)

    def test_private_limits(self):
        # Independent enumeration, including fractional-cent truncation and equality.
        for i in range(1, 11):
            old = trial.profile(i, 246, "stable", 64)
            new = trial.profile(i, 246, 3, 8)
            for first in (0, 1, 2, 7, 11, 100, 579, 6000):
                for z in (0, first * 8 // 10, first, first + 1, first * 12 // 10):
                    for high in (z + 1, z + 2, z + first + 1):
                        expected = []
                        for cohort in (
                            [old[1]] if old[0] else [],
                            [old[1]],
                            old[2],
                            old[3],
                            [new[1]] if new[0] else [],
                            new[2],
                        ):
                            expected.append(
                                sum(z <= first * x // 100 < high for x in cohort)
                            )
                        self.assertEqual(
                            tuple(expected), trial.demand(first, high, z, old, new)
                        )

    def test_no_lookahead_and_no_credit_transfer(self):
        opening = (10, {k: flags(1) for k in range(10)})
        repeat = (2, {1: flags(1), 0: flags(0)})
        a, b, c = list(trial.fold([opening, repeat, repeat]))
        self.assertEqual(a[2][0][:8], (10, 10, 0, 0, 0, 0, 0, 0))
        # One token goes to code 0 (a miss) although code 1 will have a request.
        self.assertEqual(b[2][0][:8], (1, 1, 2, 1, 1, 1, 0, 0))
        self.assertEqual(c[2][0][:8], (1, 1, 1, 1, 1, 0, 0, 0))
        self.assertEqual(next(trial.fold([repeat]))[2][0][5], 0)

    def test_credit_survives_useful_prefetch_only(self):
        first = (10, {k: flags(1) for k in range(10)})
        periods = [first] + [(1, {0: flags(5)})] * 12
        records = [row[2][0] for row in trial.fold(periods)]
        self.assertEqual(sum(r[5] for r in records), 12)
        self.assertEqual(sum(r[6] for r in records), 12)
        self.assertEqual(sum(r[7] for r in records), 60)

    def test_empty_and_adversarial_pulse(self):
        opening = (60, {k: flags(1) for k in range(60)})
        empty = (60, {k: flags(0) for k in range(60)})
        bill = useful = waste = 0
        for _, _, rows in trial.fold([opening, empty] * 6 + [(0, {})]):
            d = dict(zip(trial.FEATURES, rows[0], strict=True))
            waste += d["limited"] - d["limited_hits"]
            self.assertLessEqual(10 * waste, useful)
            useful += d["keys"]
            bill += d["keys"] + d["limited"] - d["limited_hits"]
        self.assertEqual((bill, useful, waste), (396, 360, 36))

    def test_archived_costs_and_mutations(self):
        good = trial.verified()
        for key, table in good["strata"].items():
            with self.subTest(panel=key):
                for p in table["policies"].values():
                    self.assertLessEqual(
                        10 * p["limited"]["checks"], 11 * p["merged"]["checks"]
                    )
                    self.assertEqual(
                        p["possible"]["warm_agents"], p["independent"]["checks"]
                    )
                    self.assertEqual(
                        p["merged"]["checks"],
                        p["limited"]["checks"] - p["limited"]["waste"],
                    )
        bad = copy.deepcopy(good)
        bad["strata"]["observed"]["policies"]["one"]["limited"]["checks"] -= 1
        with self.assertRaises(ValueError):
            trial.validate(bad)
