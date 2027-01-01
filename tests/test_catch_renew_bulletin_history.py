"""Timing, overflow, publication, cancellation, and public aggregate checks."""

import unittest
from bisect import bisect_right
from collections import Counter

from optional import catch_renew_bulletin_history as h
from optional import catch_renew_bulletin_history_lead as n
from optional import catch_renew_bulletin_history_replay as r
from optional import catch_renew_bulletin_history_stream as raw
from optional.catch_renew_watchlist_history_change import Drop

W = raw.WEEK


class Clock(unittest.TestCase):
    def test_registration_phase(self):
        self.assertEqual(r.wake(91, 399, r.Policy()), 691)
        self.assertEqual(r.wake(91, 399, r.Policy(absolute=True)), 600)
        self.assertEqual(r.wake(91, 391, r.Policy()), 691)
        self.assertEqual(r.wake(91, 361, r.Policy(publish=30)), 691)

    def test_reconnect(self):
        self.assertEqual(r.wake(1, 5, r.Policy(outages=True)), 901)
        self.assertEqual(r.wake(1, 5, r.Policy(outages=True, resume=True)), 780)
        self.assertEqual(r.wake(1, 5, r.Policy(late=2)), 901)
        self.assertEqual(r.wake(0, 1, r.Policy(60, missed=True)), 60)
        self.assertEqual(r.wake(0, 600, r.Policy(60, missed=True)), 780)

    def test_outage_grid(self):
        for t in range(0, 14400, 47):
            for rule in r.policies().values():
                due = r.wake(11, t + 11, rule)
                self.assertGreater(due, t + 11 + rule.publish)
                if rule.missed:
                    self.assertNotIn(due // 60 % 20, (0, 3, 11, 12))
                if rule.outages:
                    self.assertGreaterEqual(due % 14400, 780)
                if not rule.resume:
                    self.assertEqual(
                        (due - (0 if rule.absolute else 11)) % rule.period, 0
                    )

    def test_proof(self):
        self.assertEqual(r.quantile(Counter({3: 4, 4: 2, 5: 1}), 50), 3)
        self.assertEqual(r.quantile(Counter({3: 4, 4: 2, 5: 1}), 95), 5)
        self.assertIsNone(r.quantile(Counter(), 50))

    def test_actual_age(self):
        inputs = raw.collect(
            [
                (W, [("view", 42, 1, 100)]),
                (W + 252, [("view", 42, 2, 95)]),
                (W + 342, [("view", 42, 3, 96)]),
            ],
            9,
        )
        self.assertEqual(inputs.starts, {(W + 252, 42): [(W, True)]})
        result = r.simulate("cosmetics", inputs)
        self.assertEqual(result["clocks"]["300"]["groups"]["other"]["available"], 1)
        self.assertEqual(result["clocks"]["300"]["p50"], 48)
        self.assertEqual(result["clocks"]["900"]["groups"]["other"]["changed"], 1)
        h.verify_boards(result)

    def test_per_user_closing(self):
        rows = [
            (W, [("view", 42, i, 100) for i in (1, 2, 3, 4)]),
            (
                W + 50,
                [
                    ("purchase", 42, 1, 100),
                    ("remove_from_cart", 42, 2, 100),
                    ("cart", 42, 3, 0),
                ],
            ),
            (W + 300, [("view", 42, 4, 95)]),
        ]
        inputs = raw.collect(rows, 9)
        self.assertEqual(inputs.starts, {})
        self.assertEqual(inputs.audit["sameSecondView"], 1)

    def test_promo_enrollment(self):
        rows = [
            (W, [("view", 1, 7, 110)]),
            (W + 5, [("view", 1, 6, 100)]),
            (W + 50, [("view", 1, 3, 95)]),
        ]
        result = r.simulate("cosmetics", raw.collect(rows, 9))
        self.assertEqual(result["cohorts"]["other"]["alreadyActive"], 1)
        self.assertEqual(result["cohorts"]["other"]["enrolled"], 1)

    def test_unclear_registration(self):
        rows = [
            (W, [("view", 1, 2, 100), ("view", 1, 4, 130)]),
            (W + 1, [("view", 1, 7, 120)]),
            (W + 50, [("view", 1, 3, 95)]),
        ]
        result = r.simulate("cosmetics", raw.collect(rows, 9))
        self.assertEqual(result["cohorts"]["other"]["ambiguous"], 1)
        self.assertEqual(result["cohorts"]["other"]["enrolled"], 1)

    def test_expiry_and_tail(self):
        inp = raw.Inputs(
            [Drop(W, 1, 95, 2, W + 400, W + 100)],
            {(W, 1): [(1, True), (270, True)]},
            {1: (0, 0)},
            W + 100,
            Counter(),
        )
        keys = list(r.cohort_rows(inp, lambda t: "x", {"x": Counter()}))
        table, _ = r.clocks(inp, keys, ["x"])
        self.assertEqual(table["300"]["groups"]["x"]["expired"], 1)
        self.assertEqual(table["300"]["groups"]["x"]["unobserved"], 1)


class Public(unittest.TestCase):
    def test_tie_and_reentry(self):
        rows = [
            Drop(50, 9, 95, 0, 120, 60),
            Drop(50, 5, 98, 0, 70, 64),
            Drop(51, 2, 95, 0, 60, 59),
        ]
        shelf = r.Shelf(rows)
        for i in range(3):
            shelf.apply((rows[i].start, 2, 0, i))
        self.assertEqual([shelf.rank(0, row) for row in rows], [3, 2, 1])
        shelf.apply((60, 1, 0, 2))
        self.assertEqual(shelf.rank(0, rows[0]), 2)
        shelf.apply((70, 1, 0, 1))
        self.assertEqual(shelf.rank(0, rows[0]), 1)

    def test_active_limit(self):
        rows = [Drop(W, i, 100, 0, W + 4, W + 1) for i in range(301)]
        data = raw.Inputs(rows, {}, {i: (i, W) for i in range(301)}, W + 300, Counter())
        assignment, turns = r.changes(data, 1000)
        res = r.ranking(
            data,
            lambda t: "x",
            ["x"],
            [(W + 1, 300, W + 20), (W + 3, 300, W + 20), (W + 3, 1, W + 20)],
            assignment,
            turns,
        )
        self.assertEqual(
            res["x"]["300"],
            {"first": 1, "overflow": 3, "coveredByFallback": 1, "fallbackLost": 2},
        )
        fleet = r.fleets(data, turns)["300"]
        self.assertEqual(fleet["checks"], 300)
        self.assertEqual(fleet["overflowChecks"], 4)
        self.assertEqual(fleet["syncOverflow"], 300)
        self.assertEqual(fleet["extraRows"], 4 * 301)
        self.assertEqual(fleet["syncExtraRows"], 300 * 301)

    def test_boundaries(self):
        data = raw.Inputs(
            [], {}, {k: (k, W + k) for k in range(301)}, W + 900, Counter()
        )
        assignment, turns = r.changes(data, 300)
        self.assertEqual(assignment[300], 1)
        self.assertEqual(assignment[299], 0)
        fleet = r.fleets(data, turns)["300"]
        self.assertEqual(fleet["bulletinRows"], 0)
        self.assertEqual(fleet["checks"], 1500)
        self.assertEqual(fleet["catalogRows"], sum(900 - k for k in range(301)))


class Disclosure(unittest.TestCase):
    def test_against_direct_ticks(self):
        ts = [
            200,
            201,
            222,
            530,
            537,
            538,
            800,
            801,
            899,
            1000,
            1060,
            1110,
            1210,
            1250,
            5000,
        ]
        for target in ts:
            for period, lead, spread in n.SETTINGS:
                cache = {}
                for entered in range(0, target, 13):
                    t = entered
                    calls = 1
                    while t < target:
                        s = ts[bisect_right(ts, t)]
                        t = (
                            min(t + period, s + entered % spread)
                            if s <= t + lead
                            else t + period
                        )
                        calls += 1
                    self.assertEqual(
                        n.forecast(ts, target, entered, period, lead, spread, cache),
                        (t, calls),
                    )

    def test_unrelated_drops(self):
        self.assertEqual(
            n.forecast([50, 80, 90, 200], 200, 0, 300, 300, 1, {}), (200, 5)
        )
        self.assertEqual(
            n.forecast([50, 80, 90, 200], 200, 0, 300, 30, 1, {}), (300, 2)
        )
        self.assertEqual(n.forecast([50, 80, 90, 200], 200, 0, 60, 0, 1, {}), (240, 5))

    def test_fingerprints(self):
        doc = h.check()
        n.check(doc, h.PIN)
        self.assertEqual(sum(doc["files"].values()), 21577969)
        c = doc["markets"]["cosmetics"]
        self.assertEqual(h.total(c["cohorts"])["enrolled"], 281908)

    def test_reject_tamper(self):
        doc = h.check()
        c = doc["markets"]["cosmetics"]
        c["boards"]["1000"]["loads"]["300"]["extraRows"] = 0
        with self.assertRaises(ValueError):
            h.verify_boards(c)
