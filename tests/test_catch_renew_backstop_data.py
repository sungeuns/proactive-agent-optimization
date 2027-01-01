"""Bounded backup delivery, separated from observed price histories."""

import unittest
from collections import Counter
from copy import deepcopy
from fractions import Fraction

from optional import catch_renew_backstop_data as b


class RetryBudget(unittest.TestCase):
    def test_ties_and_returns(self):
        for span, age in ((10, 0), (11, 1), (60, 1), (61, 2), (3600, 2), (3601, 3)):
            with self.subTest(span=span):
                # A matching quote after even a one-second exit is a new episode.
                self.assertEqual(
                    b.availability([0, span, span + 1], [90, 0, 90], 0, 100), age
                )
                self.assertEqual(
                    b.availability([0, span, span + 1], [90, 101, 90], 0, 100), age
                )
                self.assertEqual(
                    b.availability([0, span, span + 1], [90, 99, 90], 0, 100), 3
                )

    def test_credits_accrue_before_receipt_and_do_not_overflow(self):
        self.assertEqual(b.budget([1, 19, 20, 21, 40], 5), [20, 40])
        self.assertEqual(b.budget(range(1000, 1010), 5), list(range(1000, 1005)))
        self.assertEqual(b.budget(range(1000, 1010), 30), list(range(1000, 1010)))

    def test_skip_ahead_matches_one_event_at_a_time(self):
        for cap in (1, 5, 30):
            for period in (1, 9, 19, 20, 21, 99, 721):
                credit = 0
                candidates = []
                result = []
                for i in range(1, 3001):
                    if i % 20 == 0:
                        credit = min(cap, credit + 1)
                    if i % period < 4:
                        candidates.append(i)
                        if credit:
                            credit -= 1
                            result.append(i)
                self.assertEqual(result, b.budget(candidates, cap))
                self.assertLessEqual(len(result), 150)

    def test_noisy_receipt(self):
        required, seen, hidden = b.responses([7] * 12 + [0] * 101, 7)
        self.assertEqual(required, list(range(1, 13)))
        self.assertEqual(seen, [1, 2, 3, 4, 6, 7, 8, 9, 11, 12, 112])
        self.assertEqual(hidden, 2)
        rows = b.scenario([7] * 12 + [0] * 101, 7, [3] * 113)
        self.assertEqual(rows["noisy5"]["denied"], 10)
        self.assertEqual(rows["noisy5"]["redundant"], 1)

    def test_future_changes_do_not_affect_sends(self):
        slots = [i // 13 % 50 for i in range(1300)]
        rows = [b.scenario(slots, 21, [age] * len(slots)) for age in range(4)]
        for name in b.POLICIES:
            for k in ("sent", "redundant", "denied", "hidden"):
                self.assertEqual(len({row[name][k] for row in rows}), 1)
            self.assertEqual(rows[0][name]["available"], 0)
            self.assertEqual(rows[1][name]["available"], 0)
            self.assertEqual(rows[2][name]["available"], rows[2][name]["before_hour"])
            self.assertEqual(rows[3][name]["available"], rows[2][name]["available"])
            self.assertEqual(rows[3][name]["before_hour"], 0)

    def test_all_phase_pairs(self):
        events = [
            (t, str(i), i % 4)
            for i, t in enumerate([0, 599, 600, 600, 29999, 30000, 30001, 52000] * 11)
        ]
        rows = b.tally(sorted(events), 0, 600)
        row = rows["all"]
        self.assertEqual(row["sent"], len(events) * 50)
        # Enumerate both clocks explicitly. Repeated times fail as one cluster.
        for cutoff in (False, True):
            successes = 0
            for first in range(50):
                for second in range(50):
                    successes += sum(
                        t // 600 % 50 == first
                        and t // 600 % 50 != second
                        and (age == 2 if cutoff else age >= 2)
                        for t, _, age in events
                    )
            self.assertEqual(b.expected(row, hourly=cutoff), Fraction(successes, 2500))
            self.assertEqual(
                b.expected(row, 50, hourly=cutoff), Fraction(successes, 5000)
            )
            self.assertEqual(b.expected(row, 100, hourly=cutoff), 0)
        for invalid in (True, -1, 101):
            with self.assertRaises(ValueError):
                b.expected(row, invalid)

    def test_fewer_credits_in_a_burst(self):
        ages = [3] * 1000
        burst = b.scenario([1] * 950 + [0] * 50, 0, ages)
        spread = b.scenario([i % 20 for i in range(1, 1001)], 0, ages)
        self.assertEqual(burst["ack5"]["available"], 8)
        self.assertEqual(spread["ack5"]["available"], 50)
        self.assertEqual(burst["ack30"]["available"], 33)
        self.assertEqual(burst["failures"]["available"], 50)

    def test_checked_summary_and_corruption(self):
        raw = b.FILE.read_bytes()
        tables = b.verify(raw)["years"]
        self.assertEqual(set(tables), {"2022", "2023", "2024", "2025"})
        self.assertEqual(
            sum(t["seconds"]["3600"]["failures"]["sent"] for t in tables.values()),
            76771,
        )
        with self.assertRaises(ValueError):
            b.verify(raw + b" ")
        source = b.price.verify(b.price.FILE.read_bytes())["years"]["2025"]
        table = deepcopy(tables["2025"])
        table["seconds"]["600"]["ack5"]["available"] += 1
        with self.assertRaises(ValueError):
            b.validate(table, source)
        table = deepcopy(tables["2025"])
        table["seconds"]["3600"]["noisy30"]["max_sent"] = True
        with self.assertRaises(ValueError):
            b.validate(table, source)

    def test_tables_in_report(self):
        tables = b.verify(b.FILE.read_bytes())["years"]
        report = (b.ROOT / "research/catch-renew-backstop-data.ko.md").read_text()
        for yr, table in tables.items():
            group = table["seconds"]["3600"]
            wanted = [group[k]["available"] for k in b.POLICIES[1:]]
            self.assertIn(
                f"| {yr} | " + " | ".join(f"{n:,}" for n in wanted) + " |", report
            )
        for block in b.BLOCKS:
            row = Counter()
            for table in tables.values():
                row.update(table["seconds"][str(block)]["ack30"])
            label = {600: "10분", 3600: "1시간", 21600: "6시간"}[block]
            values = [
                row[k] for k in ("sent", "denied", "late", "available", "before_hour")
            ]
            self.assertIn(
                f"| {label} | " + " | ".join(f"{n:,}" for n in values) + " |", report
            )
        for name in b.POLICIES:
            row = Counter()
            for table in tables.values():
                row.update(table["seconds"]["3600"][name])
            amounts = (
                row["sent"] / b.POSITIONS,
                float(b.expected(row)),
                float(b.expected(row, hourly=True)),
            )
            self.assertIn(
                " | " + " | ".join(f"{amount:,.2f}" for amount in amounts) + " |",
                report,
            )
