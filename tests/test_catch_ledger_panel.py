import json
import random
import unittest
from collections import Counter
from datetime import date, timedelta
from unittest.mock import patch

from optional import catch_ledger_panel as p

T = p.Terms(90000, "2026-11-12", "2026-11-02", "name", b"other")
DAY = date(2026, 11, 2)


def compare(*days):
    state = {}
    result = []
    for i, values in enumerate(days):
        out = p.snapshot(state, i, DAY + timedelta(days=i), {"shop": values})
        result.append(out)
    return result


class LedgerTests(unittest.TestCase):
    def test_depth_keeps_each_link_separate(self):
        other = T._replace(price=70000)
        self.assertEqual(p.match({"x": other, "y": T._replace(end="2026-11-30")}, T), 1)
        for depth, v in enumerate(
            (
                other,
                T._replace(end="2026-11-11"),
                T._replace(start="2026-11-01"),
                T._replace(description="other"),
                T._replace(extra=b"terms"),
                T,
            )
        ):
            self.assertEqual(p.match({"old": v}, T), depth)

    def test_single_repeat_and_grouping(self):
        def board(code):
            return {i: {code: T} for i in range(10)}

        first, new, back, same = compare(board("A"), board("B"), board("A"), board("A"))
        self.assertEqual(first["base"]["initial"], 10)
        c = new["cells"]["day.single.first"]
        self.assertEqual((c["m5"], c["groups"], c["branchDays"]), (10, 1, 1))
        self.assertEqual(back["cells"]["day.single.return"]["m5"], 10)
        self.assertEqual(same["cells"]["day.single.retain"]["unchanged"], 10)

    def test_gaps_and_repetition(self):
        a = {"0": {"p": T}, "1": {"q": T}}
        b = {"0": {"p": T, "r": T}}
        c = {"1": {"p": T}}
        one, two, three, four, five = compare(a, b, c, {}, c)
        self.assertEqual(one["base"]["initial"], 2)
        self.assertEqual(two["cells"]["day.multi.first"]["replace"], 0)
        self.assertEqual(two["cells"]["day.multi.retain"]["unchanged"], 1)
        self.assertEqual(
            three["cells"]["productGap.single.first"]["hiddenKnownCode"], 1
        )
        self.assertFalse(four["cells"])
        self.assertEqual(five["cells"]["branchGap.single.retain"]["unchanged"], 1)
        state = {}
        p.snapshot(state, 0, DAY, {"shop": a})
        q = T._replace(start=T.end, end="2026-11-20")
        x = p.snapshot(state, 1, DAY + timedelta(days=10), {"shop": {"0": {"p": q}}})
        cell = x["cells"]["calendar.single.retain"]
        self.assertEqual((cell["disjoint"], cell["samePriceDateChange"]), (1, 1))

    def test_period_carries_state_without_looking_ahead(self):
        files = [(None, str(DAY + timedelta(days=i))) for i in range(3)]

        def trial(code):
            boards = [{"shop": {"s": {k: T}}} for k in ("X", "X", code)]
            with patch.object(p, "observe", side_effect=boards):
                return p.panel(files)

        start, change = trial("X"), trial("Z")
        self.assertEqual(start["early"], change["early"])
        self.assertEqual(p.combine(change["late"], kinds=("first",))["m5"], 1)
        self.assertEqual(p.combine(start["late"], kinds=("retain",))["m5"], 1)

    def test_randomized_rolling_candidates_match_independent_history(self):
        rng = random.Random(4510)
        visited = set()
        state = {}
        history = []
        for i in range(20):
            board = {}
            for sku in range(11):
                codes = rng.sample(range(7), rng.randrange(4))
                if codes:
                    board[sku] = {
                        k: T._replace(
                            price=100 + rng.randrange(3),
                            description=str(rng.randrange(2)),
                        )
                        for k in codes
                    }
            row = p.snapshot(state, i, DAY + timedelta(days=i), {"test": board})
            counter = Counter()
            for sku, items in board.items():
                old = next((b[sku] for b in reversed(history) if sku in b), {})
                for k, v in items.items():
                    if old and (sku, k) not in visited:
                        for depth in range(6):
                            if any(a[:depth] == v[:depth] for a in old.values()):
                                counter[depth] += 1
                    visited.add((sku, k))
            history.append(board)
            observed = p.combine(row, kinds=("first",))
            for depth in range(6):
                self.assertEqual(p.equal(observed, depth), counter[depth])

    def test_description_differs_from_other_terms_and_raw_times(self):
        def capture(**changes):
            state = p.Capture()
            row = {
                "chainid": "1",
                "storeid": "2",
                "promotionid": "3",
                "promotiondescription": "deal",
                "promotionitems": "",
                "promotionstartdate": "2026-11-01",
            }
            state.add({**row, **changes})
            return next(iter(state.more.values()))

        self.assertEqual(
            capture(),
            capture(
                promotionid="4",
                promotionupdatedate="2026-11-05",
                promotionstartdate="2026-11-03",
            ),
        )
        self.assertNotEqual(capture(), capture(clubid="1"))
        self.assertNotEqual(capture(), capture(promotiondescription="deal "))

    def test_recorded(self):
        data = p.validate(json.loads(p.OUT.read_bytes()))
        whole = data["totals"]["all"]
        self.assertEqual(p.combine(whole)["rows"], 1_951_719)
        day = p.combine(whole, ("day",), ("single",))
        self.assertEqual(
            (day["rows"], p.equal(day, 3), day["m3"]), (1_316_102, 1_313_191, 1559)
        )
        new = p.combine(whole, ("day",), ("single",), ("first",))
        self.assertEqual((new["rows"], new["m3"], p.equal(new, 4)), (472, 170, 0))
        self.assertEqual((new["groups"], new["branchDays"]), (89, 89))
        self.assertEqual(p.combine(whole, kinds=("first",))["m3"], 675)
        self.assertEqual(p.combine(whole, kinds=("retain",))["disjoint"], 217)
        self.assertEqual(p.combine(whole, kinds=("return",))["rows"], 204)

    def test_detect_synthetic_mistakes(self):
        for field in ("rows", "knownCode", "groups", "source"):
            data = json.loads(p.OUT.read_bytes())
            block = next(
                s["cells"]["day.single.first"]
                for series in data["series"].values()
                for s in series.values()
                if "day.single.first" in s["cells"]
            )
            block[field] = 10**6
            data["totals"] = p.prior.totals(data["series"])
            with self.assertRaises(ValueError):
                p.validate(data)
