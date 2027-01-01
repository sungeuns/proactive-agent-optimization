"""Synthetic campaign sequences plus offline checks of aggregate evidence."""

import json
import random
import unittest
from collections import Counter
from datetime import date, timedelta
from unittest.mock import patch

from optional import catch_origin_panel as p

DAY = date(2026, 4, 2)
A = ("shop", "east")
B = ("shop", "west")
C = ("another", "west")
W = ("2026-04-01", "2026-05-01")
EXT = ("2026-04-01", "2026-05-20")
CUT = ("2026-04-01", "2026-04-27")
LATER = ("2026-04-02", "2026-05-01")


def graph(promo, n=1, w=W, price=100):
    return {str(i): [(promo, w, price)] for i in range(n)}


def replay(*frames):
    state = {}
    return [
        p.snapshot(state, i, DAY + timedelta(days=i), stores)
        for i, stores in enumerate(frames)
    ]


class OriginPanelTests(unittest.TestCase):
    def test_changes_and_returns_have_disjoint_priority(self):
        old = {"p": (W, 100)}
        for dates, value, gap, kind in [
            (W, 100, False, "stable"),
            (W, 100, True, "return"),
            (W, 25, True, "price"),
            (LATER, 25, True, "start"),
            (EXT, 25, False, "extend"),
            (CUT, 100, False, "shorten"),
        ]:
            self.assertEqual(p.classify(old, {"p": (dates, value)}, "p", gap), kind)
        self.assertEqual(
            p.classify(old, {"p": (W, 100), "q": (W, 100)}, "q", False), "add"
        )
        self.assertEqual(p.classify(old, {"q": (W, 100)}, "q", False), "replace")

    def test_gap_is_not_a_reset_or_a_price_change(self):
        board = graph("p", 2)
        state = {}
        for i, frame in enumerate(
            [{A: board, B: board}, {A: graph("p")}, {A: board, B: board}]
        ):
            row = p.snapshot(state, i, DAY + timedelta(days=i * 2), frame)
        same = row["links"]["stable"]
        self.assertEqual((same["rows"], same["calendarGap"], same["gap"]), (1, 1, 0))
        back = row["links"]["return"]
        self.assertEqual((back["rows"], back["branchGap"], back["gap"]), (3, 2, 3))
        self.assertEqual(row["cost"]["review"]["groups"], 2)
        self.assertEqual(row["cost"]["branchOnly"]["rows"], 1)
        self.assertEqual(row["cost"]["allReturns"]["rows"], 0)

    def test_mixed_gaps_and_changed_dates_still_need_review(self):
        old = graph("p", 2)
        series = replay(
            {A: old, B: old}, {}, {B: graph("p")}, {A: graph("p", 2, EXT), B: old}
        )
        result = series[-1]
        self.assertEqual(result["links"]["extend"]["wholeGap"], 2)
        self.assertEqual(result["links"]["return"]["wholeGap"], 0)
        self.assertEqual(result["links"]["return"]["branchGap"], 1)
        self.assertEqual(result["cost"]["combined"]["rows"], 3)
        self.assertEqual(result["cost"]["allReturns"]["rows"], 2)

    def test_rotation_and_old_ids_are_not_fresh_pairs(self):
        a, b = graph("p"), graph("q")
        both = {"0": a["0"] + b["0"]}
        rows = replay({A: a}, {A: b}, {A: a}, {A: both}, {A: graph("q", 2)})
        self.assertEqual(rows[0]["cost"]["first"]["rows"], 1)
        self.assertEqual(rows[1]["links"]["replace"]["signalSameTerms"], 1)
        self.assertEqual(rows[1]["cost"]["residual"]["rows"], 0)
        self.assertEqual(rows[2]["links"]["replace"]["seenPair"], 1)
        self.assertEqual(rows[2]["cost"]["residual"]["rows"], 1)
        self.assertEqual(rows[3]["links"]["add"]["seenPair"], 1)
        self.assertEqual(rows[3]["links"]["stable"]["rows"], 1)
        self.assertEqual(rows[4]["links"]["newSku"]["establishedId"], 1)
        self.assertEqual(rows[4]["cost"]["review"]["rows"], 0)

    def test_groups_keep_unique_histories_and_chains(self):
        old = graph("p", 2)
        current = graph("q", 2)
        other = old | {"1": [("x", W, 100)]}
        records = replay(
            {A: old, B: other, C: old}, {A: current, B: current, C: current}
        )
        cost = records[1]["cost"]["review"]
        self.assertEqual((cost["rows"], cost["groups"], cost["central"]), (6, 4, 4))
        self.assertEqual(records[1]["campaigns"]["shared"], 1)
        agree = replay({A: old, B: old, C: old}, {A: current, B: current, C: current})
        self.assertEqual(agree[1]["cost"]["review"]["central"], 2)
        prior = {A: graph("p"), B: graph("p", price=99)}
        different = replay(prior, {A: graph("q"), B: graph("q")})
        self.assertEqual(different[1]["cost"]["review"]["central"], 2)

    def test_merchant_collisions_are_measured_before_pooling(self):
        west = {
            "0": [("a", W, 110), ("b", EXT, 100), ("c", W, 100)],
            "1": [("c", W, 100)],
        }
        east = {"0": [(k, W, 100) for k in "abc"]}
        state = {}
        first = p.snapshot(state, 0, DAY, {A: east, B: west})
        second = p.snapshot(
            state,
            1,
            date(2026, 5, 1),
            {A: {"2": [("a", ("2026-05-01", "2026-05-14"), 100)]}},
        )
        r = first["campaigns"]
        self.assertEqual(
            (
                r["shared"],
                r["conflict"],
                r["datesConflict"],
                r["skusConflict"],
                r["amountsConflict"],
            ),
            (3, 3, 1, 1, 1),
        )
        self.assertEqual(first["cost"]["first"]["central"], 7)
        self.assertEqual(second["campaigns"]["disjointDates"], 1)
        self.assertEqual(second["campaigns"]["disjointSkus"], 1)

    def test_current_campaign_is_checked_even_outside_group(self):
        # Both branches add product 0 to q, one has another product in q.
        current = {A: graph("q"), B: graph("q", 2)}
        prior = {A: graph("p"), B: graph("p")}
        changed = replay(prior, current)[1]
        self.assertEqual(changed["cost"]["review"]["central"], 2)
        self.assertEqual(changed["cost"]["newSku"]["central"], 1)
        self.assertEqual(changed["cost"]["combined"]["rows"], 0)

    def test_ten_and_hundred_boundaries(self):
        for size in (1, 9, 10, 99, 100):
            result = replay({A: graph("p", size)}, {A: graph("p", size, w=EXT)})
            c = result[-1]["cost"]["review"]
            self.assertEqual(
                (c["ten"], c["hundred"]), (int(size >= 10), int(size >= 100))
            )
            self.assertEqual(result[-1]["cost"]["residual"], c)

    def test_forward_split_ignores_future_and_retains_state(self):
        def run(end):
            frames = [{A: graph("p")}, {A: graph("p")}, {A: graph(end)}]
            days = [
                (None, (DAY + timedelta(days=i)).isoformat())
                for i in range(len(frames))
            ]
            with patch.object(
                p.bridge,
                "observe",
                side_effect=[(Counter(days=1), f, None) for f in frames],
            ):
                return p.panel(days)

        same, other = run("p"), run("q")
        self.assertEqual(same["early"], other["early"])
        self.assertEqual(same["late"]["links"]["stable"]["rows"], 1)
        self.assertEqual(other["late"]["links"]["replace"]["rows"], 1)

    def test_randomized_multilabel_changes_match_independent_sets(self):
        rng = random.Random(7405)
        seen, previous, state = set(), set(), {}
        for i in range(25):
            stores, current = {}, set()
            for shop in (A, B, C):
                graph_i = {}
                periods = [rng.choice((W, EXT)) for _ in range(5)]
                for sku in range(12):
                    codes = rng.sample(range(5), rng.randrange(4))
                    if codes:
                        items = [
                            (f"event{c}", periods[c], rng.choice((100, 110)))
                            for c in codes
                        ]
                        graph_i[f"private{sku}"] = items
                        current.update((shop, f"private{sku}", *item) for item in items)
                if i % 7 or shop != A:
                    stores[shop] = graph_i
                else:
                    current = {row for row in current if row[0] != shop}
            row = p.snapshot(state, i, DAY + timedelta(days=i), stores)
            stable = current & previous
            known = sum(record[:2] in seen for record in current)
            self.assertEqual(row["links"]["stable"]["rows"], len(stable))
            self.assertEqual(row["cost"]["review"]["rows"], known - len(stable))
            self.assertNotIn("private", json.dumps(row))
            self.assertNotIn("event", json.dumps(row))
            previous = current
            seen.update(record[:2] for record in current)

    def test_offline_validates_provenance_and_pair_totals(self):
        evidence = p.validate(json.loads(p.OUT.read_bytes()))
        total = evidence["totals"]["all"]
        self.assertEqual(total["scope"]["days"], 102)
        self.assertEqual(sum(row["rows"] for row in total["links"].values()), 2_194_494)
        self.assertEqual(total["campaigns"]["conflict"], 16_061)
        self.assertEqual(total["links"]["return"]["wholeGap"], 34_806)
        self.assertEqual(total["cost"]["review"]["rows"], 106_559)
        self.assertEqual(total["cost"]["combined"]["groups"], 11_924)
        self.assertEqual(total["cost"]["combined"]["central"], 4_771)
        self.assertEqual(
            evidence["totals"]["late"]["cost"]["combined"]["groups"], 3_822
        )
        key = next(iter(evidence["series"]))
        row = evidence["series"][key]["early"]
        row["cost"]["review"]["central"] = row["cost"]["review"]["groups"] + 1
        evidence["totals"] = p.totals(evidence["series"])
        with self.assertRaises(ValueError):
            p.validate(evidence)
