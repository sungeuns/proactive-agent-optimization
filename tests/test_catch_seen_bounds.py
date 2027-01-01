import hashlib
import json
import unittest
from fractions import Fraction
from itertools import combinations, product

from optional import catch_seen_bounds as lab
from optional.catch_seen_bounds import FAIL, FALSE, LOST, NEGATIVE, OK, Offer


class DisplayInformation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(lab.FILE.read_bytes())

    def test_full_record_and_pre_analysis_plan(self):
        first = lab.PLAN.read_bytes().split("## 첫 집계".encode())[0].rstrip() + b"\n"
        self.assertEqual(
            hashlib.sha256(first).hexdigest(),
            "9a14b5e61e27914454fdfd295378af9691626b1cd2fcd052e01624f0b08b43ca",
        )
        lab.verify(self.saved)

    def test_sparse_formula_by_enumerating_hidden_sets(self):
        for n in range(1, 9):
            for u in range(1, n + 1):
                for kept in range(n - u + 1):
                    unknown = n - kept
                    possible = list(combinations(range(unknown), u))
                    for k in range(1, n + 1):
                        discovered = [
                            sum(i < k for i in missing) for missing in possible
                        ]
                        actual = lab.sparse(n, u, k, kept)
                        self.assertEqual(
                            actual["marginal_ratio"], Fraction(n, max(k, n - kept))
                        )
                        self.assertLessEqual(actual["cumulative_ratio"], Fraction(4, 3))
                        self.assertEqual(
                            actual["first"], Fraction(sum(discovered), len(possible))
                        )
                        self.assertEqual(
                            actual["chance_any"],
                            Fraction(sum(bool(d) for d in discovered), len(possible)),
                        )
                        self.assertEqual(
                            actual["first"] + actual["repeat_displays"], min(k, unknown)
                        )
                        self.assertEqual(actual["first"] + actual["repeat_checks"], k)
                        if kept == n - u:
                            self.assertEqual(
                                actual["marginal_ratio"], Fraction(n, max(u, k))
                            )
                            self.assertEqual(
                                actual["first"], actual["known_failure_queue"]
                            )

    def test_large_ratio_has_a_small_cumulative_effect(self):
        self.assertEqual(
            lab.sparse(100, 50, 50, 50)["cumulative_ratio"], Fraction(4, 3)
        )
        result = lab.sparse(100, 1, 1, 99)
        self.assertEqual(result["marginal_ratio"], 100)
        self.assertEqual(result["cumulative_ratio"], Fraction(10000, 9901))
        partial = lab.sparse(100, 1, 1, 98)
        self.assertEqual(partial["marginal_ratio"], 50)
        self.assertEqual(partial["repeat_displays"], Fraction(1, 2))
        for invalid in [(1, 2, 1, 0), (True, 1, 1, 0), (5, 4, 1, 2), (3, 0, 2, 1)]:
            with self.assertRaises(ValueError):
                lab.sparse(*invalid)

    def test_oracle_by_slot_assignments(self):
        for schedule in lab.windows("individual", 2):
            # Explicitly assign one item at each nonempty slot, then deduplicate.
            result = max(
                len(
                    {
                        item
                        for t, item in enumerate(order)
                        if item is not None and schedule[t][item] == OK
                    }
                )
                for order in product(*(tuple(row) or (None,) for row in schedule))
            )
            self.assertEqual(lab.optimum(schedule), result)

    def test_earliest_deadline_under_common_failures(self):
        for n in (2, 3):
            for schedule in lab.windows("shared", n):
                best = lab.optimum(schedule)
                for name in ("seen", "seen_early_rotate"):
                    self.assertEqual(lab.simulate(schedule, name)["first"], best)
        data = self.saved["two_items"]["shared"]
        self.assertLess(data["policies"]["rotate"]["first"], data["bound"])

    def test_ordered_retries_can_starve_the_other_item(self):
        a, b = Offer(0, 0, 3, 10), Offer(1, 0, 3, 11)
        cases = [{a: FAIL, b: OK}] * 3
        self.assertEqual(lab.simulate(cases, "seen")["first"], 0)
        self.assertEqual(lab.simulate(cases, "seen_early_rotate")["first"], 1)

    def test_urgency_versus_arrival(self):
        a, b = Offer(0, 0, 2, 10), Offer(1, 1, 3, 11)
        cases = [{a: FAIL}, {a: OK, b: OK}, {b: OK}]
        self.assertEqual(lab.simulate(cases, "seen_new")["first"], 1)
        self.assertEqual(lab.simulate(cases, "seen")["first"], 2)
        cases = [{a: FAIL}, {a: FAIL, b: OK}, {b: FAIL}]
        self.assertEqual(lab.simulate(cases, "seen_new")["first"], 1)
        self.assertEqual(lab.simulate(cases, "seen")["first"], 0)

    def test_ambiguous_receipt_forces_a_tradeoff(self):
        a = Offer(0, 0, 2, 10)
        recovered = [{a: FAIL}, {a: OK}]
        duplicated = [{a: LOST}, {a: OK}]
        self.assertEqual(lab.simulate(recovered, "seen")["first"], 1)
        self.assertEqual(lab.simulate(duplicated, "seen")["duplicates"], 1)
        self.assertEqual(lab.simulate(recovered, "attempted")["first"], 0)
        self.assertEqual(lab.simulate(duplicated, "attempted")["duplicates"], 0)
        self.assertEqual(lab.simulate([{a: FALSE}, {a: OK}], "seen")["false_holds"], 1)
        self.assertEqual(
            lab.simulate([{a: NEGATIVE}, {a: OK}], "retry_definite")["first"], 1
        )

    def test_recent_receipt_is_not_a_complete_ledger(self):
        a = Offer(0, 0, 3, 10)
        for b in (a._replace(unit=9), a._replace(fee=1), a._replace(end=4)):
            cycle = [{a: OK}, {b: OK}, {a: OK}]
            self.assertEqual(lab.simulate(cycle, "seen")["first"], 2)
            self.assertEqual(lab.simulate(cycle, "seen")["duplicates"], 0)
            self.assertEqual(
                lab.simulate(cycle, "seen", ledger="last")["duplicates"], 1
            )

    def test_restart_and_persistence(self):
        a, b = Offer(0, 0, 2, 10), Offer(1, 0, 2, 11)
        schedule = [{a: OK, b: OK}] * 2
        lost = lab.simulate(schedule, "seen", restart="lost")
        kept = lab.simulate(schedule, "seen", restart="receipts")
        self.assertEqual((lost["first"], lost["duplicates"]), (1, 1))
        self.assertEqual((kept["first"], kept["duplicates"]), (2, 0))

    def test_utility_bound_by_all_observable_decision_trees(self):
        # A depth-three binary observation tree has seven nodes and three actions
        # per node (A, B, hold). Each send can have three equally likely outcomes.
        frontier = set()
        outcomes = list(product((OK, FAIL, LOST), repeat=3))
        for tree in product(range(3), repeat=7):
            total = duplicates = 0
            for history in outcomes:
                displayed = set()
                node = 0
                for outcome in history:
                    item = tree[node]
                    if item != 2 and outcome != FAIL:
                        duplicates += item in displayed
                        displayed.add(item)
                    node = 2 * node + 1 + int(item != 2 and outcome == OK)
                total += len(displayed)
            frontier.add((total, duplicates))
        for cost in (0, Fraction(1, 2), 1, 2):
            best = max(Fraction(hit - cost * dup, 27) for hit, dup in frontier)
            self.assertEqual(best, lab.best_utility(cost))

    def test_definite_failures_only_when_duplicates_forbidden(self):
        results = self.saved["receipts"]["definite"]["policies"]
        self.assertEqual(results["retry_definite"]["duplicates"], 0)
        self.assertGreater(
            results["retry_definite"]["first"], results["attempted"]["first"]
        )
        self.assertGreater(results["seen_early_rotate"]["duplicates"], 0)
