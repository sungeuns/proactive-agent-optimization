"""Price and total caps stay private in a cohort of fixed first-opportunity watches."""

import json
import unittest
from copy import deepcopy
from itertools import product

from optional import frontier_history as study
from tools.sale_times import Invalid


def masks(initial, days):
    methods, goals = study.trace(initial, days)
    return dict(zip(study.METHODS, methods, strict=True)), dict(
        zip(study.GOALS, goals, strict=True)
    )


class FrontierHistory(unittest.TestCase):
    def test_all_first_and_second_threshold_crossings(self):
        # Exhaustively compare to the earliest one and two occasions for every
        # possible buyer in this discrete model. The issuer never sees a cap.
        domain = (None, (2, 6), (3, 5), (4, 4), (3, 3), (5, 5))
        for quotes in product(domain, repeat=4):
            one = two = 0
            for p, t in product(range(2, 5), range(2, 7)):
                events = [
                    1 << i
                    for i, q in enumerate(quotes)
                    if q is not None and q[0] <= p and q[1] <= t
                ]
                one |= sum(events[:1])
                two |= sum(events[:2])
            methods, _ = masks(5, quotes)
            self.assertEqual((methods["pair"], methods["pair2"]), (one, two))

    def test_any_one_lost_day_matches_full_except_an_unrecoverable_first_day(self):
        domain = (None, (2, 6), (3, 5), (4, 4), (3, 3), (5, 5))
        for quotes in product(domain, repeat=4):
            methods, goals = masks(5, quotes)
            for target, loss in product(goals.values(), (1, 2, 4, 8)):
                remaining = target & ~loss
                earliest = remaining & -remaining
                self.assertEqual(methods["pair2"] & earliest, earliest)

    def test_fees_three_levels_break_independent_record_comparison(self):
        methods, goals = masks(100, [(80, 105), (94, 94), (90, 100)])
        self.assertEqual(methods["either"], 3)
        self.assertEqual(methods["pair"], 7)
        self.assertEqual(goals["merchandise90"], 4)
        self.assertEqual(goals["plain"], 6)
        self.assertEqual(methods["bounded"], 6)

    def test_two_levels_allow_simpler_records(self):
        domain = (None, (70, 85), (70, 70), (90, 105), (90, 90), (95, 95), (100, 100))
        for quotes in product(domain, repeat=4):
            methods, _ = masks(100, quotes)
            self.assertEqual(methods["pair"], methods["either"])

    def test_clock_boundaries_and_rounding(self):
        self.assertEqual(study.rate(105, 18, True), (11, 79))
        self.assertEqual(study.rate(105, 17, True), (11, 158))
        self.assertEqual(study.rate(105, 18, False), (11, 158))
        self.assertEqual(study.rate(1, 21, True), (1, 1))
        vals = (100, 95, 95, 95) + 11 * (None,)
        variants, goals, _, _ = study.history(100, True, vals)
        self.assertEqual(variants[study.METHODS.index("price")], 1)
        self.assertEqual(variants[study.METHODS.index("total")], 5)
        self.assertEqual(goals[0], 4)

    def test_ties_and_late_registration(self):
        table = study.empty()
        seq = (100, 70, 70, None, None, None, None, 100, 70, 70) + (None,) * 5
        study.group(table, 100, True, [seq] + [(100,) + (None,) * 14] * 4)
        study.validate(table, 1)
        self.assertEqual(table["lateRegistered"], 1)
        self.assertEqual(table["lost"]["pair"]["plain"], [0, 0, 0])
        self.assertEqual(table["lost"]["pair2"]["plain"], [0, 1, 1])
        self.assertEqual(table["late"]["original"]["plain"], [0, 0, 0])
        self.assertEqual(table["late"]["fresh"]["plain"], [1, 1, 1])
        self.assertEqual(table["late"]["merged"]["plain"], [1, 1, 1])

    def test_no_day_22_data_means_no_new_enrollments(self):
        table = study.empty()
        study.group(table, 100, False, [(100,) + (None,) * 14] * 5)
        study.validate(table, 1)
        self.assertEqual(table["lateRegistered"], 0)
        self.assertEqual(table["lossDays"], 0)

    def test_checked_summary(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(study.hashlib.sha256(raw).hexdigest(), study.PIN)
        data = study.verify(json.loads(raw))
        self.assertEqual(study.encode(data), raw)
        copy = deepcopy(data)
        copy["all"]["reduced"]["now"]["daily"]["rows"] -= 1
        with self.assertRaises(Invalid):
            study.verify(copy)
        record = copy["months"]["2025-07"]["fixed"]
        self.assertEqual(record["lateRegistered"], 0)
        record["lost"]["pair2"]["plain"][1] += 1
        with self.assertRaises(Invalid):
            study.validate(record, record["groups"])


if __name__ == "__main__":
    unittest.main()
