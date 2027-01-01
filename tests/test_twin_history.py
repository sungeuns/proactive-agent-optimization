"""Cross-check closed first discounts and budget fairness without the original CSVs."""

import copy
import unittest
from itertools import product

from optional import twin_history as h


def explicit(line):
    k = len(line) - 1
    before = line[0]
    opened = [d for d in range(1, k + 1) if line[d] < before]
    first = opened[0] if opened else k + 1
    end = next((i for i in range(first + 1, k + 1) if line[i] >= before), k + 1)
    return first, end


class TwinHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = h.report()
        cls.panel = cls.data["metrics"]["2026-10"]["10-31"]

    def test_all_short_paths_and_phases_against_day_by_day(self):
        k = 5
        lines = list(product(range(1, 4), repeat=k + 1))
        profiles = [h.decode(h.encode(line), k) for line in lines]
        for line, p in zip(lines, profiles, strict=True):
            first, end = explicit(line)
            self.assertEqual((p.start + 1, p.end + 1), (first, end))
            self.assertEqual(p.exact, end <= k and line[end] == line[0])
            for day in range(1, k + 1):
                self.assertEqual((p.down >> (day - 1)) & 1, line[day] < line[day - 1])
                self.assertEqual((p.high >> (day - 1)) & 1, line[day] < max(line[:day]))
                self.assertEqual((p.lower >> (day - 1)) & 1, line[day] < line[0])
        for period in h.PERIODS:
            for phase in range(period):
                gets = hits = late = delay = 0
                for line in lines:
                    first, end = explicit(line)
                    for day in range(1, k + 1):
                        if day % period != phase:
                            continue
                        gets += 1
                        if line[day] < line[0]:
                            if end <= k:
                                if day < end:
                                    hits += 1
                                    delay += day - first
                                else:
                                    late += 1
                            break
                c = h.periodic(profiles, k, period, phase)
                self.assertEqual(
                    (
                        c["gets"],
                        c["in_window"],
                        c["late_other_window"],
                        c["delay_days"],
                    ),
                    (gets, hits, late, delay),
                )

    def test_first_return_and_unresolved_both_spend_budget(self):
        lines = [[10, 7, 7, 7, 7], [10, 9, 10, 6, 10]]
        rows = [h.decode(h.encode(row), 4) for row in lines]
        # The first watch has no observed end. Its early match uses the only slot.
        c = h.trial(rows, 4, "lower", 1)
        self.assertEqual(
            (c["in_window"], c["one_day_missed"], c["late_other_window"]), (0, 1, 1)
        )
        self.assertEqual(c["gets"], 3)
        self.assertEqual(h.trial(rows, 4, "down")["same_day"], 1)
        self.assertEqual(h.trial(rows, 4, "late_down")["in_window"], 0)

    def test_synthetic_reference_does_not_establish_new_drop(self):
        p = h.decode(h.encode([10, 15, 12, 9, 10]), 4)
        self.assertEqual((p.high, p.start_high, p.lower), (0b1110, 0b0010, 0b0100))
        self.assertEqual(h.trial([p], 4, "start_high")["in_window"], 0)
        self.assertEqual(h.trial([p], 4, "down")["gets"], 2)

    def test_pinned_counts_and_preprocessing(self):
        z = self.panel
        self.assertEqual(
            (z["initial"], z["complete"], z["closed"], z["exact"]),
            (36223, 19403, 5479, 3609),
        )
        self.assertEqual(z["duration"]["1"], 1437)
        self.assertEqual(z["rows"], {"once": 1359706, "pairwise": 2643287})
        self.assertEqual(z["joined"], 773811)
        other = self.data["metrics"]["2025-10"]["10-31"]
        self.assertEqual((other["complete"], other["closed"]), (2, 0))
        self.assertNotIn("budgets", other)
        self.assertEqual(z["calendar"]["1"][0]["gets"], 283426)
        self.assertEqual(z["only"]["down"]["gets"], 16836)
        self.assertEqual(z["only"]["lower"]["gets"], 9622)
        self.assertEqual(z["only"]["start_high"]["missed"], 656)

    def test_fixed_cap_and_rank_sensitivity(self):
        for windows in self.data["metrics"].values():
            for v in windows.values():
                for denominator, budget in v.get("budgets", {}).items():
                    cap = v["complete"] // int(denominator)
                    for outcome in budget["runs"].values():
                        self.assertLessEqual(outcome["peak"], cap)
                        self.assertLessEqual(
                            outcome["same_day"], budget["same_day_oracle"]
                        )
                        self.assertEqual(
                            outcome["missed"] + outcome["in_window"], v["closed"]
                        )
        ten = self.panel["budgets"]["10"]
        self.assertEqual(ten["runs"]["round"]["in_window"], 2290)
        outcomes = [ten["runs"]] + [r["10"] for r in self.panel["rotation_sensitivity"]]
        ratios = []
        for r in outcomes:
            self.assertEqual(r["down"]["gets"], r["round"]["gets"])
            self.assertEqual(r["down"]["same_day"], 5479)
            ratios.append(r["down"]["same_day"] / r["round"]["same_day"])
        self.assertLess(min(ratios), 10)
        self.assertGreater(max(ratios), 10)
        one = self.panel["budgets"]["100"]
        self.assertEqual(one["same_day_oracle"], 3020)
        self.assertEqual(one["runs"]["lower"]["in_window"], 1706)
        self.assertEqual(one["runs"]["down"]["in_window"], 1139)

    def test_invalid_metadata_and_dates(self):
        data = copy.deepcopy(self.data["panels"])
        data["2026-10"]["daily_rows"][0] += 1
        with self.assertRaises(ValueError):
            h.calculate(data)
        for invalid in ([5], [2, 0], [1] * 23):
            with self.assertRaises(ValueError):
                h.encode(invalid)
