"""Checks for the deterministic policy study. Run with Python's unittest runner or directly."""

import random
import unittest
from collections import Counter
from itertools import product

if __package__:
    from . import policies as p
else:
    import policies as p


class PilotTests(unittest.TestCase):
    def test_complete_grid(self):
        rows = p.pilot()["rows"]
        self.assertEqual(len(rows), 375)
        counts = Counter((r["profile"], r["surface"], r["intent"]) for r in rows)
        self.assertEqual(
            counts,
            Counter({cell: 5 for cell in product(p.PROFILES, p.SURFACES, p.INTENTS)}),
        )
        self.assertEqual(sum(r["eligible"] for r in rows), 100)
        self.assertEqual(sum(r["hit"] for r in rows), 75)
        for row in rows:
            self.assertEqual(
                row["eligible"], row["intent"] == "watch" and row["case"] != "cancelled"
            )
            if row["intent"] != "watch" or not row["readable"]:
                self.assertEqual(row["reads"] + row["callbacks"], 0)

    def test_labels_are_independent(self):
        trial = p.observe(p.Merchant(), p.User(), [], True)
        self.assertTrue(p.assess(p.YES, trial)["hit"])
        self.assertEqual(p.assess(p.NO, trial)["invalid"], 1)
        wrong = [
            (725, "S", "KRW", p.LIMIT),
            (725, "Q", "USD", p.LIMIT),
            (725, "Q", "KRW", p.LIMIT + 1),
        ]
        self.assertEqual(p.assess(p.YES, (wrong, 0, 0))["invalid"], 3)

    def test_receipt_boundaries_and_dedup(self):
        receipts = [(at, "Q", "KRW", p.LIMIT) for at in [719, 735, 764, 765]]
        row = p.assess(p.YES, (receipts, 2, 0))
        self.assertEqual(
            (row["delay"], row["timely"], row["duplicate"], row["invalid"]),
            (15, False, 1, 2),
        )
        self.assertTrue(p.assess(p.YES, ([(720, "Q", "KRW", p.LIMIT)], 0, 0))["timely"])

    def test_stress_controls(self):
        report = p.controls()
        checked = {r["case"]: r["checked"] for r in report["rows"]}
        self.assertEqual(
            {k for k, v in checked.items() if v["invalid"]},
            {"uncorrected-page-after-cancellation"},
        )
        self.assertEqual(
            {k for k, v in checked.items() if v["hit"]},
            {"baseline", "retry-storm", "restock", "last-fresh-hint", "slow-page"},
        )
        self.assertEqual(checked["retry-storm"]["callbacks"], 13)
        self.assertEqual(checked["retry-storm"]["reads"], 2)
        self.assertEqual(checked["revoked-in-flight"]["reads"], 1)
        self.assertEqual(checked["stale-replay"]["reads"], 0)
        self.assertEqual(checked["slow-page"]["delay"], 13)
        self.assertEqual(report["trust_hint"]["duplicate"], 12)
        self.assertEqual(report["trust_hint"]["false_windows"], 10)

    def test_restock_transition(self):
        shop = p.Merchant(restock=True)
        self.assertEqual(
            [shop.snapshot(t)[3] for t in [719, 720, 764, 765]],
            [False, True, True, False],
        )


class PairedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = p.paired()
        cls.panels = cls.report["panels"]

    def test_budgets_and_pairs(self):
        for name, table in self.panels.items():
            self.assertEqual(set(table), set(p.POLICIES))
            for result in table.values():
                n = result["n"]
                self.assertLessEqual(result["reads"], 2 * n)
                if name == "exactly_two_reads":
                    self.assertEqual(n, 16200)
                    self.assertEqual(result["reads"], 2 * n)
                self.assertEqual(
                    result["wins_vs_random"] - result["losses_vs_random"],
                    result["hit"] - table["random"]["hit"],
                )
                self.assertEqual(
                    result["wins_vs_random"]
                    + result["losses_vs_random"]
                    + result["ties_vs_random"],
                    n,
                )
                self.assertEqual(result["hit"] + result["missed"], n)
                self.assertLessEqual(result["timely"], result["hit"])
                self.assertEqual(result["invalid"] + result["duplicate"], 0)

    def test_independent_intersection_oracle(self):
        # Compute hits from closed intervals only. Avoid Merchant, observe, assess,
        # simulation clocks and the signal reader. Receipt at end is excluded.
        totals, timely = Counter(), Counter()
        cells = product((5, 45, 180), (-60, -10, 0, 3, 60), (0, 2, 20, 60), (0, 8, 30))
        for k, (duration, shift, lag, page) in enumerate(cells):
            rng = random.Random(25122026 + k)
            for i in range(120):
                a, b = int(rng.random() * 1440), int(rng.random() * 1439)
                for loss in [False, True]:
                    delay = 720 + shift
                    signal = lag <= 30 and not (loss and i % 5 == 0)
                    schedules = {
                        "random": [a - delay, b + int(b >= a) - delay],
                        "periodic": [6 * i - delay, 6 * i - shift],
                        "scheduled": [2 - shift, 12 - shift],
                        "push": [lag, lag + 10] if signal else [],
                        "hybrid": [12 - shift] + ([lag] if signal else []),
                    }
                    for policy, offsets in schedules.items():
                        hits = [t for t in offsets if page <= t <= duration - 2]
                        totals[policy] += bool(hits)
                        timely[policy] += any(t <= 13 for t in hits)
        for policy, row in self.panels["all"].items():
            self.assertEqual(row["n"], 43200)
            self.assertEqual(
                (row["hit"], row["timely"]), (totals[policy], timely[policy])
            )

    def test_failure_regimes(self):
        self.assertEqual(self.panels["lag_60"]["push"]["hit"], 0)
        self.assertGreater(self.panels["lag_60"]["scheduled"]["hit"], 0)
        self.assertEqual(
            self.panels["loss_20"]["push"]["hit"] * 5,
            self.panels["loss_0"]["push"]["hit"] * 4,
        )
        for row in self.panels["page_30"].values():
            self.assertEqual(row["timely"], 0)

    def test_exact_random_expectation(self):
        # Count the complement via unordered pairs rather than multiplying probabilities.
        rates = []
        for duration, lag in product((5, 45, 180), (0, 8, 30)):
            remaining = 1440 - len(range(lag, duration - 1))
            rates.append(1 - (remaining * (remaining - 1) // 2) / (1440 * 1439 // 2))
        self.assertAlmostEqual(
            self.report["expected_random_rate"], sum(rates) / 9, places=7
        )


if __name__ == "__main__":
    unittest.main()
