"""Offline unit minima, missing fields and group-size cross-checks."""

import unittest
from copy import deepcopy

from optional import lantern_tide_units as u


def row(item="2", offer="blank", weighted="0", cap="blank", through=0):
    return [3, item, offer, weighted, cap, through, "blank"]


class TideUnits(unittest.TestCase):
    def test_bands_preserve_fractional_and_missing_values(self):
        for token, label in (
            ("0", "zero"),
            ("0.99", "below_one"),
            ("1.0", "1"),
            ("2.00", "2"),
            ("3", "3"),
            ("4.0", "4"),
            ("5", "5-9"),
            ("9", "5-9"),
            ("10", "10+"),
            ("99.02", "fraction_above_one"),
            ("1.01", "fraction_above_one"),
            ("''", "blank"),
            (None, "absent"),
            ("-1", "other"),
        ):
            self.assertEqual(u.band(token), label)
            self.assertEqual(u.coarse(label), u.h.quantity(token))

    def test_explicit_integer_minima_across_all_request_sizes(self):
        for minimum in range(1, 21):
            label = u.band(str(minimum))
            for where, entry in (("item", row(label)), ("offer", row("absent", label))):
                self.assertEqual(u.scope(entry), where)
                for count in u.QUANTITIES:
                    verdict = (
                        "below"
                        if count < minimum
                        else "equal"
                        if count == minimum
                        else "above"
                    )
                    self.assertEqual(u.decision(entry, count), verdict)

    def test_no_substitution_for_ambiguous_quantity_or_unit(self):
        for entry in (
            row("blank"),
            row("0"),
            row("zero"),
            row("2", "2"),
            row("3", "2"),
            row("below_one"),
            row("fraction_above_one"),
            row("other", "3"),
            row(weighted="1"),
        ):
            for count in u.QUANTITIES:
                self.assertEqual(u.decision(entry, count), "unknown")
        for n in (0, True, 5, 2.0):
            with self.assertRaises(ValueError):
                u.decision(row(), n)

    def test_positive_upper_bound_and_zero_marker_are_separate(self):
        entry = row(cap="positive", through=3)
        self.assertEqual(
            [u.decision(entry, n) for n in u.QUANTITIES],
            ["below", "equal", "above", "over_cap"],
        )
        self.assertEqual(u.decision(row(cap="zero"), 4), "above")
        with self.assertRaises(ValueError):
            u.verify_row(row(cap="zero", through=1))

    def test_mixed_group_sizes_and_amounts_count_different_things(self):
        second = row("absent", "3")
        second[0] = 4
        doc = u.summarize([row(), row("1"), second])
        self.assertEqual(doc["cohort"], [3, 10])
        self.assertEqual(doc["requests"]["2"]["below"], [1, 4])
        self.assertEqual(doc["scopes"]["item"]["by_size"]["3"]["2"], [1, 3])
        self.assertEqual(doc["scopes"]["offer"]["by_size"]["4"]["3"], [1, 4])

    def test_pinned_summary_partitions_and_missing_rows(self):
        data = u.load()
        block = data["summary"]["combined"]
        self.assertEqual(block["cohort"], [581, 1361])
        for result in block["requests"].values():
            self.assertEqual(
                [sum(col) for col in zip(*result.values(), strict=True)],
                block["cohort"],
            )
        copy = deepcopy(data)
        copy["summary"]["combined"]["requests"]["1"]["below"][0] += 1
        with self.assertRaises(ValueError):
            u.check(copy)
        days = next(iter(data["sellers"].values()))
        next(iter(days.values())).pop()
        data["summary"] = u.summaries(data["sellers"])
        with self.assertRaises(ValueError):
            u.check(data)


if __name__ == "__main__":
    unittest.main()
