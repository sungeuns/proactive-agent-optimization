"""Independent scheduling checks for a shared weekly budget of item reads."""

import unittest
from bisect import bisect_left
from itertools import product

from optional import lantern_latch_pulse_gap_shared as shared

WEEK = 7 * 86400
POLICIES = ("solo", "pool", "guard")


def expected(arrivals, policy):
    """Determine admission by counting preceding competitors for each hit."""
    admitted = [[] for _ in arrivals]
    n = len(arrivals)
    for i, hits in enumerate(arrivals):
        for j, t in enumerate(hits):
            if policy == "solo":
                keep = j < 4
            elif policy == "guard" and j == 0:
                keep = True
            else:
                exempt = int(policy == "guard")
                rank = 0
                for other, rivals in enumerate(arrivals):
                    # Lower item indices precede i at the same second.
                    before = bisect_left(rivals, t + int(other < i))
                    rank += max(0, before - exempt)
                keep = rank < (4 - exempt) * n
            if keep:
                admitted[i].append(t)
    return admitted


class Shared(unittest.TestCase):
    def check_schedule(self, arrivals, policy):
        original = [hits[:] for hits in arrivals]
        actual = shared.choose(arrivals, policy)
        self.assertEqual(arrivals, original)
        self.assertIsInstance(actual, list)
        self.assertEqual(actual, expected(original, policy))
        n = len(arrivals)
        hits = sum(map(len, arrivals))
        nonempty = sum(bool(a) for a in arrivals)
        totals = {
            "solo": sum(min(4, len(a)) for a in arrivals),
            "pool": min(4 * n, hits),
            "guard": nonempty + min(3 * n, hits - nonempty),
        }
        self.assertEqual(sum(map(len, actual)), totals[policy])
        self.assertLessEqual(totals[policy], 4 * n)
        for options, chosen in zip(original, actual, strict=True):
            self.assertIsInstance(chosen, list)
            self.assertEqual(chosen, options[: len(chosen)])
            if options and policy != "pool":
                self.assertEqual(chosen[0], options[0])
        return actual

    def test_all_pairs_of_subsets_of_six_seconds(self):
        subsets = [[i + 1 for i in range(6) if mask & (1 << i)] for mask in range(64)]
        for left, right in product(subsets, repeat=2):
            for policy in POLICIES:
                self.check_schedule([left[:], right[:]], policy)

    def test_late_first_hit_survives_only_with_protection(self):
        arrivals = [list(range(1, 16)), [], [WEEK - 1]]
        solo, pool, guard = [self.check_schedule(arrivals, p) for p in POLICIES]
        self.assertEqual(solo, [list(range(1, 5)), [], [WEEK - 1]])
        self.assertEqual(pool, [list(range(1, 13)), [], []])
        # The silent item's reserved slot cannot be borrowed using hindsight.
        self.assertEqual(guard, [list(range(1, 11)), [], [WEEK - 1]])

    def test_final_slot_ties_use_input_index_and_not_number_of_earlier_hits(self):
        arrivals = [list(range(1, 8)) + [50], [20, 21, 50], [22, 23, 50]]
        for policy in ("pool", "guard"):
            actual = self.check_schedule(arrivals, policy)
            self.assertEqual([50 in xs for xs in actual], [True, False, False])
            swapped = self.check_schedule(arrivals[::-1], policy)
            self.assertEqual([50 in xs for xs in swapped], [True, False, False])
            self.assertNotEqual(actual, swapped[::-1])

    def test_every_prefix_makes_the_same_choices_without_future_arrivals(self):
        arrivals = [
            list(range(1, 30)),
            [2, 9, 15, 17, 20],
            [3, 11, 15, 23],
            [],
            [27, WEEK - 1],
        ]
        for policy in POLICIES:
            final = self.check_schedule(arrivals, policy)
            for t in [*range(31), WEEK - 2, WEEK - 1]:
                prefix = [[s for s in a if s <= t] for a in arrivals]
                seen = [[s for s in a if s <= t] for a in final]
                self.assertEqual(shared.choose(prefix, policy), seen)

    def test_singleton_quiet_weeks_and_largest_group(self):
        for policy in POLICIES:
            for arrivals in (
                [[]],
                [[1, 2, 3, 4, 5, WEEK - 1]],
                [[] for _ in range(100)],
            ):
                self.check_schedule(arrivals, policy)
            burst = [list(range(1, 402))] + [[WEEK - 1] for _ in range(99)]
            chosen = self.check_schedule(burst, policy)
            self.assertEqual(
                len(chosen[0]), {"solo": 4, "pool": 400, "guard": 301}[policy]
            )

    def test_saturation_counts_gains_and_losses_separately(self):
        row = {p: dict.fromkeys(shared.FIELDS, 0) for p in POLICIES}
        first = list(range(1, 18, 2))
        shared.tally(row, [first, [20]], [[(t, t + 1) for t in first], [(20, 21)]])
        self.assertEqual(row["solo"]["recovered"], 5)
        self.assertEqual(row["pool"]["gained"], 4)
        self.assertEqual(row["pool"]["lost"], 1)
        self.assertEqual(row["pool"]["starved"], 1)
        self.assertEqual(row["guard"]["gained"], 3)
        self.assertEqual(row["guard"]["lost"], 0)
        self.assertEqual(row["guard"]["starved"], 0)

    def test_delayed_hits_credit_each_live_span_only_once(self):
        row = {p: dict.fromkeys(shared.FIELDS, 0) for p in POLICIES}
        shared.tally(row, [[4, 7, 8, 10]], [[(1, 4), (7, 10)]])
        for arm in row.values():
            self.assertEqual((arm["wakes"], arm["recovered"]), (4, 1))

    def test_layouts_visit_every_item_once(self):
        for n in (1, 5, 19, 20, 21, 97, 100, 109, 301):
            for label, groups in shared.layouts(n):
                self.assertEqual(sorted(i for g in groups for i in g), list(range(n)))
                size = int(label.removeprefix("stride"))
                self.assertTrue(all(0 < len(g) <= size for g in groups))

    def test_pinned_replay_summary(self):
        self.assertIsInstance(shared.read(), dict)
