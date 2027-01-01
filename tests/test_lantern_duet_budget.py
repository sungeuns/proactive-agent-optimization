"""Check policy search against one-observation partitions and hard cases."""

import unittest
from collections import defaultdict
from itertools import chain

from optional import lantern_duet_budget as b


class Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = b.matrix(b.d.load())

    def test_pinned(self):
        data = b.gather()
        self.assertEqual(
            (b.d.lab.ROOT / b.NAME).read_bytes(), b.d.lab.h.lab.canonical(data)
        )
        self.assertEqual(
            data["main"]["policies"],
            {
                "brief": [[8, 16], [16, 24], [16, 24]],
                "scope": [[13, 16], [16, 19], [16, 19]],
                "limit": [[11, 16], [16, 21], [16, 21]],
                "full": [[16, 16]] * 3,
            },
        )
        self.assertEqual(data["detail"]["both"]["first_brief"], 1)

    def test_search_space(self):
        self.assertEqual(len(self.table), 56)
        for n, cases in ((2, 15), (3, 248), (4, 570)):
            rows = list(b.lists(n))
            self.assertEqual(len(set(rows)), cases)
            self.assertEqual(len(rows), cases)
            for order in rows:
                self.assertTrue(all(sum(k) == n for k, _ in order))
                self.assertEqual(len({k for k, _ in order}), len(order))

    def test_independent_one_cart_bound(self):
        for options in chain.from_iterable(b.lists(n) for n in range(2, 5)):
            # For each allowed probe group, if any indistinguishable store
            # disagrees about whether it is the first valid choice, abstain.
            assignments = {}
            for rule in b.RULES:
                ok = [
                    k
                    for k, cap in options
                    if (v := self.table[rule, k]) is not None and v <= cap
                ]
                assignments[rule] = ok[0] if ok else None
            best = 0
            for k, _ in options:
                observed = defaultdict(list)
                for rule, top in assignments.items():
                    observed[self.table[rule, k]].append(top == k)
                best = max(best, sum(len(v) for v in observed.values() if all(v)))
            row = b.solve(self.table, options)
            self.assertEqual(best, row["policies"]["brief"][0][0])
            self.assertEqual(
                row["eligible"], sum(x is not None for x in assignments.values())
            )
            for view, arr in row["policies"].items():
                hits = [m[0] for m in arr]
                self.assertEqual(hits, sorted(hits))
                self.assertEqual(hits[-1], row["eligible"])
                if view != "brief":
                    self.assertEqual(hits[1], row["eligible"])
                for j, (correct, cost) in enumerate(arr, 1):
                    self.assertTrue(correct <= cost <= 4 * j)
            self.assertEqual(row["policies"]["full"][0], [row["eligible"]] * 2)

    def test_two_probes_insufficient(self):
        options = (((1, 2), 302600), ((0, 3), 297600), ((3, 0), 302600))
        r = b.solve(self.table, options)
        self.assertEqual(r["policies"]["brief"], [[2, 4], [3, 6], [4, 7]])
        self.assertEqual(r["policies"]["full"], [[4, 4]] * 3)

    def test_no_valid_choice(self):
        options = (((0, 2), 198399),)
        for v in b.solve(self.table, options)["policies"].values():
            self.assertEqual(v, [[0, 0]] * 3)

    def test_validity_lost_without_current_quote(self):
        one = (((2, 0), 198400),)
        for v in b.solve(self.table, one)["policies"].values():
            self.assertEqual(v, [[4, 4]] * 3)
        t = dict(self.table)
        t.pop((b.RULES[0], (2, 0)))
        with self.assertRaises(KeyError):
            b.solve(t, one)
