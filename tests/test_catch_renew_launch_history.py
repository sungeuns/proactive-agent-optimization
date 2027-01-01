"""Small catalog selection, date cutoffs and aggregate-only regression tests."""

import unittest
from collections import Counter, defaultdict
from datetime import date

from optional import catch_renew_launch_history as launch

W = launch.WEEK
A = date(2019, 10, 8)


class Launch(unittest.TestCase):
    def test_closed_week_only(self):
        prior = {1: Counter(view=2), 2: Counter(view=1)}
        after = {2: Counter(view=100)}
        events = {2: Counter({(0, 1): 20, (1, W + 1): 2})}
        trial = launch.trial(events, [prior, after, {}, {}], 0, A)
        self.assertEqual(trial["once"]["view"]["1"]["weekly"], [0, 0, 0, 0])
        self.assertEqual(trial["weekly"]["view"]["1"]["weekly"], [0, 2, 0, 0])
        self.assertEqual(trial["weekly"]["view"]["1"]["approvals"], 2)
        self.assertEqual(launch.expectation([trial], 1), 11)
        self.assertEqual(launch.expectation([trial], 10), 22)
        launch.check_trial(trial)

    def test_entry_and_drop_on_opposite_sides(self):
        events = {2: Counter({(0, W + 1): 5, (1, W + 1): 2})}
        lost = launch.score(events, [{2}, set(), set(), set()], A)
        self.assertEqual(lost["lost"], 5)
        self.assertEqual(launch.hits(lost), 0)
        added = launch.score(events, [set(), {2}, set(), set()], A)
        self.assertEqual(launch.hits(added), 2)
        both = launch.score(events, [{2}] * 4, A)
        self.assertEqual(both["moments"], 1)
        self.assertEqual(both["firstDay"], 8)
        self.assertEqual(launch.hits(both), 7)

    def test_count_boundaries(self):
        bins = [defaultdict(Counter), defaultdict(Counter)]
        stream = [
            (W - 1, [("view", 1, 10, 100), ("view", 1, 11, 0), ("cart", 1, 12, 100)]),
            (W, [("purchase", 1, 12, 100)]),
        ]
        self.assertEqual(list(launch.weekly_activity(stream, bins)), stream)
        self.assertEqual(bins[0], {1: Counter(view=1, cart=1)})
        self.assertEqual(bins[1], {1: Counter(purchase=1)})

    def test_cap_declines_and_ignore_sales_without_views(self):
        stats = {
            1: Counter(view=5, drops=99),
            2: Counter(view=16),
            3: Counter(view=6, drops=2),
            4: Counter(purchase=30),
        }
        ranking, pool = launch.rank(stats)
        self.assertEqual(ranking["blend"], [3, 2, 1])
        self.assertEqual(ranking["purchase"], [])
        self.assertEqual(pool, {1, 2, 3})
        self.assertEqual(
            launch.rank(dict(reversed(list(stats.items())))), (ranking, pool)
        )

    def test_late_changes_do_not_choose_method(self):
        early = launch.trial(
            {1: Counter({(0, 1): 2})}, [{1: Counter(view=1)}] * 4, 0, A
        )
        late = launch.trial(
            {1: Counter({(0, 1): 200})},
            [{1: Counter(view=1, purchase=1), 2: Counter(view=2)}] * 4,
            0,
            A,
        )
        self.assertEqual(
            launch.choose([early, early, late, late, late], "once", 1), "view"
        )
        self.assertEqual(
            launch.choose([late, late, early, early, early], "once", 1), "purchase"
        )

    def test_carry_in_and_tail(self):
        stream = []
        for i, t in enumerate((W - 1, W + 10, 5 * W - 1, 5 * W, 21 * W)):
            stream.extend(
                [(t, [("view", i, 101, 100)]), (t + 1, [("view", i, 102, 95)])]
            )
        # Merge simultaneous batches for adjacent starts.
        merged = defaultdict(list)
        for t, batch in stream:
            merged[t].extend(batch)
        result = launch.replay("cosmetics", sorted(merged.items()))
        self.assertEqual(result["excluded"], {"carryIn": 2, "tail": 1})
        self.assertEqual(
            [launch.hits(t["total"]) for t in result["trials"]], [1, 1, 0, 0, 0]
        )
        self.assertEqual(result["trials"][0]["inPool"], 0)

    def test_none_is_not_a_rate(self):
        empty = launch.trial({}, [{}] * 4, 0, A)
        launch.check_trial(empty)
        self.assertEqual(launch.expectation([empty], 100), 0)
        empty["weekly"]["view"]["1"]["firstDay"] = 1
        with self.assertRaises(ValueError):
            launch.check_trial(empty)

    def test_preserved(self):
        doc = launch.check()
        self.assertEqual(sum(doc["files"].values()), 21577969)
        tests = doc["markets"]["cosmetics"]["trials"]
        self.assertEqual(launch.choose(tests, "once", 100), "view")
        late = tests[launch.TRAIN :]
        fixed = launch.summarize(late, "once", "view", 100)
        self.assertEqual(fixed["counts"], [0, 500, 5960])
        self.assertEqual(fixed["firstDays"], [0, 12, 7])
        self.assertEqual(
            (fixed["total"], fixed["moments"], fixed["weeks"]), (22984, 19, 6)
        )
        self.assertAlmostEqual(launch.expectation(late, 100), 66.35, places=2)
        weekly = launch.summarize(late, "weekly", "view", 100)
        self.assertEqual(
            (weekly["approvals"], weekly["hits"], weekly["lost"]), (520, 6186, 79)
        )
        self.assertEqual(
            sum(
                launch.hits(t["total"]) for t in doc["markets"]["electronics"]["trials"]
            ),
            0,
        )
