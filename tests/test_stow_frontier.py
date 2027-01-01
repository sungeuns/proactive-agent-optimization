"""Audit simultaneous delivery reductions without the production rank or ticket logic."""

import copy
import unittest
from itertools import product

from optional import stow_frontier as f


class Frontier(unittest.TestCase):
    def test_all_small_paths_against_union_of_first_two(self):
        # Units exceed the freight boundary. 100 cents extra in ticks 0..4.
        daily = [{1: 2400}, {1: 2500}]
        for units in product((0, 2160, 2180, 2275, 2280), repeat=5):
            slots = [{1: x} for x in units]
            got = f.replay([[(1, 2280)], [(1, 2375)]], daily, slots, set())
            observed = [(t, v + 100) for t, v in enumerate(units) if v]
            scheduled = set()
            for threshold in {v for _, v in observed if v <= 2375}:
                scheduled.update([t for t, v in observed if v <= threshold][:2])
            first = second = cancel = 0
            for cap in (2280, 2375):
                due = [t for t, v in observed if v <= cap]
                first += bool(due)
                second += len(due) > 1
                end = due[0] if due else len(slots)
                cancel += sum(t <= end for t in scheduled)
            self.assertEqual([got["first"], got["second"]], [first, second])
            self.assertEqual(got["ideal_0"], first)
            self.assertEqual(got["cancel_0"], cancel)
            self.assertEqual(got["all_0"], 2 * len(scheduled))

    def test_stopping_one_item_keeps_another_item_pending(self):
        daily = [{1: 3000, 2: 3000}, {1: 2500, 2: 2500}]
        slots = [{1: 2600, 2: 2600}, {1: 2600, 2: 2600}, {2: 2100}]
        row = f.replay([[(1, 2850), (2, 2375)]], daily, slots, set())
        # The item still above its private budget remains subscribed on tick 1.
        self.assertEqual(
            [row["all_1"], row["cancel_1"], row["cancel_0"], row["ideal_0"]],
            [5, 4, 3, 2],
        )
        self.assertEqual(row["first"], 2)
        self.assertEqual(row["second"], 1)

    def test_public_fanout_counts_non_watchlist_items_and_all_recipients(self):
        day = {i: 3000 for i in range(20)}
        row = f.replay(
            [[(1, 2850)], [(2, 2850)]],
            [day],
            [{i: 2500 for i in day}, {}, {19: 2500}],
            set(),
        )
        self.assertEqual(
            [
                row[k]
                for k in (
                    "posts",
                    "ticks",
                    "broadcast_1",
                    "broadcast_16",
                    "broadcast_0",
                )
            ],
            [21, 2, 42, 6, 4],
        )
        self.assertEqual(row["all_1"], 2)
        self.assertEqual(row["ideal_0"], 2)

    def test_cancel_is_per_watch_and_private_quote_is_not_grouped(self):
        daily = [{i: 3000 for i in range(18)}]
        row = f.replay(
            [[(i, 2850) for i in range(18)]],
            daily,
            [{i: 2500 for i in range(18)}] * 3,
            set(),
        )
        self.assertEqual(
            [row[k] for k in ("all_16", "cancel_16", "ideal_16", "first", "second")],
            [4, 2, 2, 18, 18],
        )
        base = {**row, "seller": 1, "learn": 0, "register_16": 2, "reads_16": 2}
        bills = f.costs(base, row, 16, 2, False)
        self.assertEqual(
            [bills[k] for k in ("register", "poll", "cancel", "extra", "together")],
            [2, 40, 42, 60, 44],
        )

    def test_aggregate_equal_charges_and_break_even(self):
        data = f.load()
        base = f.demand.totals(f.demand.load())
        row = f.demand.totals(data)
        self.assertEqual(
            [
                row[k]
                for k in ("all_0", "cancel_0", "ideal_0", "broadcast_0", "broadcast_1")
            ],
            [2341, 1208, 1081, 279599, 43672900],
        )
        for width in (0, 16):
            for n in (1, 2, 3):
                for local in (True, False):
                    cost = f.costs(base, row, width, n, local)
                    self.assertEqual(cost["known"], cost["poll"] - 6869 * n)
                    self.assertEqual(cost["extra"] - cost["cancel"], 1300)
                    self.assertEqual(cost["together"] - cost["cancel"], 1081)
                    for control in ("poll", "known"):
                        self.assertEqual(
                            cost[control] >= 100 * cost["cancel"], local and n == 1
                        )
                        for measure in ("extra", "together", "all", "broadcast"):
                            self.assertLess(cost[control], 100 * cost[measure])
        totals = f.costs(base, row, 0, 1, True)
        self.assertEqual(
            [
                totals[k]
                for k in (
                    "poll",
                    "known",
                    "all",
                    "cancel",
                    "extra",
                    "together",
                    "ideal",
                )
            ],
            [317394, 310525, 3689, 2556, 3856, 3637, 2429],
        )
        self.assertEqual(totals["known"] // 100 - totals["cancel"], 549)
        self.assertEqual((totals["known"] - 100 * totals["cancel"]) // 99, 554)

    def test_nonzero_registration_and_corrupt_totals(self):
        data = f.load()
        first = next(iter(data["months"]))
        for key, value in [
            ("all_1", 0),
            ("cancel_0", False),
            ("broadcast_1", 5),
            ("ticks", None),
            ("wrong", 7),
        ]:
            bad = copy.deepcopy(data)
            bad["months"][first][key] = value
            with self.assertRaises(ValueError):
                f.check(bad)
        for width, n, local in [
            (True, 1, False),
            (1, 0, True),
            (0, True, True),
            (16, 2, 0),
        ]:
            with self.assertRaises(ValueError):
                f.costs({}, {}, width, n, local)

    def test_no_overall_claim_on_an_individual_month(self):
        data = f.load()["months"]
        original = f.demand.load()["months"]
        for month, row in data.items():
            charge = f.costs(original[month], row, 0, 1, True)
            self.assertEqual(
                charge["poll"] >= charge["cancel"] * 100, month != "2019-Nov"
            )
