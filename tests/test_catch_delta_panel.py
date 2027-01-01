"""Controlled transitions and independent checks of retail delta counts."""

import copy
import json
import random
import unittest
from collections import Counter

from optional import catch_delta_panel as d

DAY = "2026-04-05"
W = ("2026-04-01", "2026-04-30")
NEXT = ("2026-04-01", "2026-05-01")
EXPIRED = ("2026-04-01", DAY)
A = ("a", "1")
B = ("b", "1")


def board(n=2, price=100, promo="deal", dates=W):
    return d.Board.read({str(i): [(promo, dates, price)] for i in range(n)})


class DeltaTests(unittest.TestCase):
    def test_full_when_the_base_is_unavailable(self):
        old = board()
        item = {A: old}
        first = d.frame([], DAY, item)
        costs = d.bridge.body({}, old.data, True)
        for lag in d.LAGS:
            row = first[str(lag)]["initial"]
            self.assertEqual(row["boards"], 1)
            self.assertEqual((row["full"], row["patch"], row["best"]), (costs[1],) * 3)
        other = d.frame([("2026-04-04", {B: old})], DAY, item)
        self.assertEqual(other["1"]["unavailable"], first["1"]["initial"])
        self.assertEqual(other["branches"]["branchesLost"], 1)

    def test_conditional_no_body_and_calendar(self):
        packet = {A: board()}
        row = d.frame([("2026-04-03", packet)], DAY, packet)["1"]["same"]
        self.assertEqual(row["boards"], 1)
        self.assertEqual(row["calendarGap"], 1)
        self.assertGreater(row["allBytes"], 0)
        self.assertEqual(row["full"] + row["patch"] + row["best"], 0)

    def test_gap_and_visible_return_are_not_removals(self):
        item = {A: board()}
        missing = d.frame([("2026-04-03", item)], "2026-04-04", {})
        self.assertEqual(missing["branches"]["branchesLost"], 1)
        self.assertFalse(d.aggregate(missing["1"]))
        frames = [("2026-04-03", item), ("2026-04-04", {})]
        now = d.frame(frames, DAY, item)
        self.assertEqual(now["branches"]["backInWindow"], 1)
        self.assertEqual(now["1"]["unavailable"]["boards"], 1)
        self.assertEqual(now["2"]["gapSame"]["boards"], 1)
        self.assertFalse(now["2"]["last"])
        altered = d.frame(frames, DAY, {A: board(1)})
        self.assertEqual(altered["2"]["gapChanged"]["leaving"], 1)

    def test_replace_dates_price_and_reused_amount(self):
        left = board().rows
        self.assertEqual(d.classify(left, board(price=99).rows), Counter())
        self.assertEqual(
            d.classify(left, board(promo="other").rows), Counter(samePriceNewNumber=2)
        )
        self.assertEqual(
            d.classify(left, board(dates=NEXT).rows), Counter(samePriceDates=2)
        )
        both = d.Board.read(
            {
                "0": [("deal", NEXT, 100), ("second", W, 100)],
                "1": [("third", NEXT, 101)],
            }
        )
        self.assertEqual(
            d.classify(left, both.rows), Counter(samePriceNewNumber=1, samePriceDates=1)
        )

    def test_latest_only_can_confuse_removal_and_silent_restart(self):
        before = board(3).rows
        before["3", "deal"] = (EXPIRED, 100)
        middle = board(1, price=50).rows
        middle["0", "new"] = (W, 100)
        error = d.overwrite(before, middle, middle, DAY)
        self.assertEqual(
            (error["missing"], error["different"], error["residual"], error["ended"]),
            (1, 1, 3, 1),
        )
        correct = d.overwrite(middle, middle, before, DAY)
        self.assertEqual(correct["wrong"], 0)
        self.assertEqual(correct["residual"], 0)

    def test_a_transition_inside_a_disconnect_may_cancel_itself(self):
        first = board()
        frames = [("2026-04-03", {A: first}), ("2026-04-04", {A: board(price=30)})]
        result = d.frame(frames, DAY, {A: first})
        self.assertGreater(result["1"]["changed"]["patch"], 0)
        self.assertEqual(result["2"]["same"]["patch"], 0)
        self.assertEqual(result["2"]["last"]["wrong"], 0)

    def test_selecting_smaller_response_after_bulk_removal(self):
        row = d.frame(
            [("2026-04-04", {A: board(500, promo="old")})], DAY, {A: board(1)}
        )["1"]["changed"]
        self.assertLessEqual(row["best"], row["patch"])
        self.assertEqual(row["best"], row["full"])
        self.assertEqual(row["leaving"], 500)
        self.assertEqual(row["arriving"], 1)

    def test_random_overwrite_error_by_set_difference(self):
        rng = random.Random(40401)

        def sample():
            return {
                k: (rng.choice((W, NEXT)), rng.randint(1, 3))
                for k in range(11)
                if rng.randrange(2)
            }

        for _ in range(120):
            base, last, current = sample(), sample(), sample()
            r = d.overwrite(base, last, current, DAY)
            untouched = {k for k in range(11) if current.get(k) == last.get(k)}
            missing = len(untouched & current.keys() - base.keys())
            residual = len(untouched & base.keys() - current.keys())
            diff = sum(
                current[k] != base[k] for k in untouched & current.keys() & base.keys()
            )
            self.assertEqual(
                (r["missing"], r["residual"], r["different"]), (missing, residual, diff)
            )
            self.assertEqual(r["wrong"], int(bool(missing + residual + diff)))

    def test_aggregate_evidence(self):
        data = d.validate(json.loads(d.OUT.read_bytes()))
        totals = data["totals"]["all"]
        self.assertEqual(totals["scope"]["days"], 102)
        for lag in d.LAGS:
            summary = d.aggregate(totals[str(lag)])
            self.assertEqual(summary["links"], 2194494)
            self.assertEqual(summary["boards"], 4615)
            self.assertLessEqual(summary["best"], summary["full"])
            self.assertLessEqual(summary["best"], summary["patch"])
            self.assertEqual(totals[str(lag)]["last"]["wrong"] == 0, lag == 1)
        self.assertEqual(data["totals"]["late"]["scope"]["days"], 37)

    def test_reject_modified_inputs_totals_and_unsupported_counts(self):
        data = json.loads(d.OUT.read_bytes())
        for field in ("sources", "totals", "series"):
            corrupted = copy.deepcopy(data)
            if field == "sources":
                corrupted[field]["program"] = "other"
            elif field == "totals":
                corrupted[field]["late"]["branches"]["boards"] += 1
            else:
                corrupted[field]["netiv_new"]["early"]["1"]["last"]["wrong"] = 1
                corrupted["totals"] = d.origin.totals(corrupted[field])
            with self.assertRaises(ValueError):
                d.validate(corrupted)
