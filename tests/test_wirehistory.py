"""No CSVs or network needed to replay the grouped daily indicators."""

import json
import unittest
from copy import deepcopy
from datetime import date

from optional import wirehistory as w


class WireHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = w.verify(json.loads(w.REPORT.read_bytes()))
        cls.early = cls.data["windows"]["early"]
        cls.late = cls.data["windows"]["late"]

    def test_unequal_observation_dates(self):
        self.assertFalse(set(self.early["dates"]) & set(self.late["dates"]))
        self.assertEqual(w.dated(self.early), [3, 4, 5, 6])
        self.assertEqual(w.dated(self.late), list(range(1, 8)))
        for block, daily, retry in (
            (self.early, [55834, 146, 146, 146], [148, 0, 144, 144]),
            (self.late, [97397, 23, 23, 23], [23, 0, 21, 21]),
        ):
            result = w.compact(block)
            self.assertEqual(result["daily"], daily)
            self.assertEqual(result["methods"]["retry"], retry)
            for k in ("change", "refresh"):
                self.assertEqual(result["methods"][k][1:], [0, 0, 0])

    def test_complete_grid_obeys_equal_caps(self):
        for block in (self.early, self.late):
            for b in w.BUDGETS:
                for loss in ("none", "first", "match"):
                    for pct in w.THRESHOLDS:
                        candidates, upper = w.candidates(block, b, pct, loss)
                        for r in (*candidates.values(), *upper.values()):
                            self.assertLessEqual(r["reads"], b * r["registered"])
                            self.assertLessEqual(r["polls"], r["reads"])
                            self.assertTrue(
                                r["same"] <= r["by_next"] <= r["ever"] <= r["targets"]
                            )
                            self.assertLessEqual(r["ever"], r["reads"])
                        if loss == "none":
                            self.assertEqual(
                                candidates["change"]["same"],
                                candidates["change"]["targets"],
                            )

    def test_strong_calendar_and_cost_criteria(self):
        one = w.compact(self.late, budget=1)
        self.assertIsNone(one["best_calendar_95"]["same"])
        self.assertEqual(one["best_calendar_95"]["by_next"], (13918, (6,)))
        self.assertEqual(
            w.compact(self.late, budget=2)["best_calendar_95"]["same"], (27830, (5, 6))
        )
        self.assertEqual(
            w.compact(self.late, pct=10)["methods"]["retry"], [38, 0, 6, 6]
        )
        self.assertEqual(
            w.compact(self.early)["tenfold_95"]["by_next"]["later_reads"], ["retry"]
        )
        for b in w.BUDGETS:
            for gains in w.compact(self.late, budget=b)["tenfold_95"].values():
                self.assertEqual(gains, {"later_reads": [], "including_initial": []})

    def test_first_change_differs_from_first_match(self):
        # Nonqualifying edit on day one. A drop and a second, still eligible
        # amount follow. The latter can rescue a miss, unlike a minimum-only feed.
        rows = [[7, 7, 6, 0, 1]]
        first = w.simulate(rows, 7, budget=2, loss="first")
        target = w.simulate(rows, 7, budget=2, loss="match")
        self.assertEqual((first["same"], target["same"], target["by_next"]), (1, 0, 1))
        self.assertEqual(w.simulate(rows, 7, budget=1)["ever"], 0)
        self.assertEqual(w.simulate(rows, 7, budget=2, poll=2)["same"], 1)

    def test_next_day_does_not_skip_missing_calendar_dates(self):
        rows = [[1, 1, 5, 0, 1]]
        missed = w.simulate(rows, 5, budget=2, mode="retry")
        self.assertEqual((missed["retries"], missed["ever"]), (0, 0))
        sweep = w.simulate(rows, 5, budget=2, poll=4)
        self.assertEqual((sweep["by_next"], sweep["ever"]), (0, 1))
        shared = w.simulate(rows, 5, budget=1, poll=1, loss="none")
        self.assertEqual((shared["reads"], shared["polls"], shared["same"]), (1, 0, 1))

    def test_conflict_return_and_missing_initial(self):
        dates = [date(2026, 12, i) for i in (18, 19, 20, 21, 22)]
        amounts = [{100}, {85, 100}, {89}, set(), {89}]
        data = {
            day: w.native.Panel(
                set(), {}, {"x": price, "y": {12, 15} if i == 0 else {1}}
            )
            for i, (day, price) in enumerate(zip(dates, amounts, strict=True))
        }
        self.assertEqual(w.group(data, dates), [[2, 10, 10, 10, 1]])
        self.assertEqual(
            w.simulate(w.group(data, dates), 15, budget=2, mode="refresh")["ever"], 1
        )

    def test_reject_wrong_provenance_or_group_counts(self):
        for key in ("plan", "manifest"):
            with self.assertRaises(ValueError):
                w.verify(self.data | {key: "wrong"})
        for col in range(5):
            changed = deepcopy(self.data)
            changed["windows"]["early"]["groups"]["bareket"][0][col] += 1
            with self.assertRaises(ValueError):
                w.verify(changed)
