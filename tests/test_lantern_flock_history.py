"""Arithmetic, cohort assignment and provenance checks for promotion groups."""

import unittest
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
from itertools import product

from optional import lantern_flock_history as f


def state(i, members, exclude=()):
    offers = {pid: set(codes) for pid, codes in members.items() if codes}
    counts = Counter(code for codes in offers.values() for code in codes)
    return f.r.State(
        date(2026, 12, 1) + timedelta(days=i),
        offers,
        dict.fromkeys(offers),
        {pid for pid, codes in offers.items() if len(codes) <= 100} - set(exclude),
        {code for code, n in counts.items() if n > 1},
    )


class FlockHistory(unittest.TestCase):
    def test_same_day_first_appearance_not_return_day(self):
        row = f.measure(
            [
                state(0, {"a": "1"}),
                state(1, {"a": "1234", "b": "6"}),
                state(2, {"a": "15"}),
                state(3, {"a": "1235", "b": "67"}),
            ]
        )
        self.assertEqual(row, [5, 5, 2, 6, 5, 3, [[0, [1, 0, 1]], [1, [2, 1, 0]]]])
        f.verify_row(row, 3)
        data = f.summarize([row])
        self.assertEqual(data["all"]["multi_groups"], 2)
        self.assertEqual(data["all"]["same_day_groups"], 1)
        self.assertEqual(data["all"]["same_day_candidates"], 2)
        self.assertEqual(data["existing"]["candidates"], 3)
        self.assertEqual(data["absent_at_start"]["same_day_candidates"], 0)

    def test_overlaps_even_with_ineligible_promotions(self):
        end = state(1, {"a": "123", "b": "34", "c": "25"}, exclude={"c"})
        self.assertEqual(
            f.measure([state(0, {"a": "1"}), end]),
            [6, 1, 3, 7, 4, 0, [[0, [1]]]],
        )
        with self.assertRaises(ValueError):
            f.measure([state(0, {}), end._replace(multiple=set())])

    def test_entry_limit_applies_to_whole_promotion(self):
        row = f.measure([state(0, {"a": range(99)}), state(1, {"a": range(101)})])
        self.assertEqual(row, [2, 0, 1, 101, 0, 0, []])
        row = f.measure([state(0, {}), state(1, {"a": range(100)})])
        self.assertEqual(row[-1], [[0, [100]]])
        f.verify_row(row, 1)

    def test_all_two_product_four_day_patterns(self):
        for masks in product(range(4), repeat=4):
            history = [
                state(i, {"a": [bit for bit in (1, 2) if mask & bit]})
                for i, mask in enumerate(masks)
            ]
            row = f.measure(history)
            f.verify_row(row, 3)
            daily = [0, 0, 0]
            for bit in (1, 2):
                seen = [bool(mask & bit) for mask in masks]
                if not seen[0] and seen[-1]:
                    daily[seen.index(True) - 1] += 1
            self.assertEqual(
                row[-1], [[int(bool(masks[0])), daily]] if any(daily) else []
            )

    def test_windows_preserve_empty_and_separate_branches(self):
        start, end = state(0, {}), state(1, {"a": "1"})
        calendar = {start.day: {"x": start, "y": start}, end.day: {"x": end, "y": end}}
        rows = f.windows(calendar, 1)[str(end.day)]
        summary = f.summarize(rows)
        self.assertEqual(summary["all"]["groups"], 2)
        self.assertEqual(summary["same_day_windows"], 0)
        later = state(2, {"a": "123"})
        calendar.pop(end.day)
        calendar[later.day] = {"x": later}
        self.assertEqual(f.windows(calendar, 2)[str(later.day)], [])
        with self.assertRaises(ValueError):
            f.measure([start, later])
        empty = f.summarize([f.measure([start, state(1, {})])])
        self.assertEqual((empty["windows"], empty["positive_windows"]), (1, 0))
        self.assertIsNone(empty["all"]["percentiles"]["50"])

    def test_bins_and_nearest_rank(self):
        sizes = [1, 2, 4, 5, 9, 10, 19, 20, 49, 50, 100]
        result = f.distribution([[0, [n]] for n in reversed(sizes)])
        self.assertEqual(
            [(v["groups"], v["candidates"]) for v in result["bins"].values()],
            [(1, 1), (2, 6), (2, 14), (2, 29), (2, 69), (2, 150)],
        )
        self.assertEqual(
            list(result["percentiles"].values()), [10, 49, 50, 100, 100, 100]
        )
        self.assertEqual(f.distribution([[0, [1]], [0, [2]]])["percentiles"]["50"], 1)

    def test_invalid_groups(self):
        for groups in (
            [[True, [2]]],
            [[2, [2]]],
            [[0, [2]]],
            [[1, [True]]],
            [[1, [1, 1]]],
            [[1, [0]]],
            [[1, [1]]],
            [[1, [101]]],
            [[1, [1]], [1, [1]]],
        ):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                f.verify_row([2, 2, 1, 2, 2, 2, groups], 1)

    def test_pinned_reference_and_tamper(self):
        doc = f.load()
        for gap, expected in (("1", (429, 6570)), ("7", (189, 13835))):
            summary = doc["summary"][gap]["combined"]
            self.assertEqual(
                (summary["windows"], summary["all"]["candidates"]), expected
            )
        altered = deepcopy(doc)
        altered["summary"]["1"]["combined"]["all"]["same_day_groups"] += 1
        with self.assertRaises(ValueError):
            f.check(altered)
        days = next(iter(doc["sellers"].values()))["1"]
        rows = next(rows for rows in days.values() if rows)
        rows.pop()
        doc["summary"] = f.combined(doc["sellers"])
        with self.assertRaises(ValueError):
            f.check(doc)


if __name__ == "__main__":
    unittest.main()
