"""Independent constraints on second-level aggregation and exploratory timing."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from optional import lantern_pledge_history as v


class Interactions(unittest.TestCase):
    def trial(self, rows, last=5000):
        data = v.empty()
        v.measure(rows, last, data)
        return data

    def test_cohorts_are_disjoint_and_do_not_include_previously_bought_items(self):
        rows = [(20, 0, user, 1000) for user in range(1, 6)]
        rows.extend(
            [
                (21, 2, 2, 1000),
                (50, 0, 3, 950),
                (50, 1, 4, 950),
                (51, 1, 1, 950),
                (57, 0, 1, 950),
                (58, 2, 3, 950),
                (59, 2, 4, 950),
            ]
        )
        r = self.trial(rows[::-1])
        self.assertEqual(r["drops"], 1)
        self.assertEqual(r["prior"]["pairs"], 2)
        self.assertEqual(r["present"]["pairs"], 1)
        self.assertEqual(r["prior"]["by_second"]["15"]["any"], 1)
        self.assertEqual(r["prior"]["by_second"]["15"]["purchase"], 0)
        self.assertEqual(r["present"]["by_second"]["15"]["purchase"], 1)

    def test_equal_second_and_endpoints(self):
        r = self.trial(
            [
                (9, 0, 1, 1100),
                (10, 0, 2, 1000),
                (15, 1, 1, 1000),
                (15, 2, 1, 1000),
                (3610, 1, 2, 1000),
                (3611, 2, 2, 1000),
            ]
        )
        self.assertEqual(r["prior"]["by_second"]["5"]["edge"], 1)
        self.assertEqual(r["prior"]["windows"]["now"]["5"], 0)
        self.assertEqual(r["prior"]["windows"]["now"]["15"], 1)
        self.assertEqual(r["prior"]["windows"]["return"]["starts"], 0)
        self.assertEqual(r["prior"]["windows"]["cart"]["starts"], 0)
        self.assertEqual(r["present"]["by_second"]["3600"]["edge"], 1)
        self.assertEqual(r["present"]["by_second"]["3600"]["purchase"], 0)

    def test_only_first_opportunity_can_start_a_window(self):
        r = self.trial(
            [
                (0, 0, 1, 1100),
                (100, 0, 2, 1000),
                (110, 1, 1, 999),
                (120, 1, 1, 1000),
                (122, 2, 1, 1000),
            ]
        )
        for mode in ("cart", "return"):
            self.assertEqual(r["prior"]["windows"][mode]["starts"], 0)
        self.assertEqual(r["prior"]["windows"]["now"]["30"], 1)
        self.assertEqual(r["prior"]["by_second"]["30"]["cheaper"], 1)

    def test_purchase_clock_and_conflicting_amounts(self):
        rows = [
            (1, 0, 1, 1100),
            (100, 0, 2, 1000),
            (200, 0, 1, 1000),
            (210, 1, 1, 1000),
            (214, 2, 1, 1000),
        ]
        w = self.trial(rows)["prior"]["windows"]
        self.assertEqual([w[m]["5"] for m in v.MODES], [0, 0, 1])
        self.assertEqual([w[m]["15"] for m in v.MODES], [0, 1, 1])
        result = self.trial(rows + [(214, 2, 1, 999)])
        self.assertEqual(result["prior"]["windows"]["cart"]["5"], 0)
        self.assertEqual(result["prior"]["by_second"]["300"]["purchase"], 1)

    def test_first_increase_is_not_counted_twice(self):
        r = self.trial(
            [(100, 0, 1, 1100), (150, 0, 2, 1000), (156, 0, 1, 1100), (160, 0, 1, 1200)]
        )
        delta = r["changed"]
        self.assertEqual(
            (delta["n"], delta["cents"], delta["at_least_10"]), (1, 100, 1)
        )
        self.assertEqual(r["prior"]["overlap"], 1)
        self.assertEqual(r["present"]["overlap"], 0)
        self.assertEqual(r["prior"]["by_second"]["15"]["dearer"], 1)

    def test_unknown_values_gap_and_censoring(self):
        rows = [(0, 0, 1, 1000), (30, 0, 2, 950)]
        self.assertEqual(self.trial(rows, last=3689)["drops"], 0)
        self.assertEqual(self.trial(rows, last=3690)["drops"], 1)
        self.assertEqual(self.trial(rows + [(30, 0, 3, 951)])["drops"], 0)
        self.assertEqual(
            self.trial([(0, 0, 1, 1000), (86401, 0, 2, 600)], last=120000)["drops"], 0
        )
        self.assertEqual(
            self.trial([(0, 0, 1, 1000), (1, 0, 3, 0), (2, 0, 2, 950)])["drops"], 0
        )

    def test_pinned_data(self):
        doc = v.load()
        r = v.combine(doc)
        self.assertEqual((r["rows"], r["drops"], r["follow"]), (21577969, 17428, 5292))
        self.assertEqual((r["prior"]["pairs"], r["present"]["pairs"]), (66912, 17431))
        self.assertEqual((r["changed"]["n"], r["changed"]["cents"]), (17, 852))
        self.assertEqual(v.combine(doc, ("nov",))["prior"]["pairs"], 6445)

    def test_disjoint_changes_in_included_purchases(self):
        doc = v.load()
        for exclude, expected in (((), (16, 20, 1)), (("nov",), (1, 2, 0))):
            w = v.combine(doc, exclude)["prior"]["windows"]
            self.assertEqual(
                (w["now"]["300"], w["return"]["900"], w["return"]["both_300_900"]),
                expected,
            )
        bad = deepcopy(doc)
        bad["parts"]["nov"]["prior"]["windows"]["return"]["both_300_900"] = 40
        with self.assertRaises(ValueError):
            v.verify(bad)

    def test_bad_dependent_counts(self):
        doc = v.load()
        for path, val in [
            (("nov", "prior", "by_second", "5", "any"), 10**5),
            (("nov", "prior", "windows", "now", "5"), 99999),
            (("feb", "changed", "n"), 1),
            (("nov", "prior", "overlap"), 3),
            (("nov", "prior", "by_second", "5", "extra"), 0),
        ]:
            tampered = deepcopy(doc)
            target = tampered["parts"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = val
            with self.assertRaises(ValueError):
                v.verify(tampered)


if __name__ == "__main__":
    unittest.main()
