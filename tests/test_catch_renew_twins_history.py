"""Calendar censoring and comparisons against an independent tiny cart oracle."""

import unittest
from hashlib import sha256
from itertools import product

from optional import catch_renew_twins_history as t


def two_sellers(a=(90, 10), b=(100, 10)):
    return {b"a": (*a, False, False), b"b": (*b, False, False)}


def calendar(boards):
    raw = {
        d: (d * 86400 + 4, board, 0) for d, board in boards.items() if board is not None
    }
    result = t.report()
    t.panel(result, raw, (0, 7))
    return result["cohorts"]["matched"]["7"]


class TwinsHistory(unittest.TestCase):
    def test_selection_is_disjoint_and_scope_fixed(self):
        board = {str(i).encode(): (20 + i, 1, bool(i % 2), False) for i in range(15)}
        board[b"invalid"] = "conflict"
        pairs = list(t.enrollment(board))
        self.assertEqual(pairs[0], ("cheapest", (b"0", b"2")))
        selected = [pair for tag, pair in pairs if tag == "matched"]
        self.assertEqual(len(selected), 7)
        self.assertEqual(len({s for pair in selected for s in pair}), 14)
        for a, b in selected:
            self.assertEqual(board[a][2:], board[b][2:])
            self.assertLessEqual(sum(board[a][:2]), sum(board[b][:2]))
        reversed_prices = {
            k: (100 - q[0], q[1], *q[2:])
            for k, q in board.items()
            if isinstance(q, tuple)
        }
        rematch = {
            frozenset(keys)
            for name, keys in t.enrollment(reversed_prices)
            if name == "matched"
        }
        self.assertEqual({frozenset(pair) for pair in selected}, rematch)

    def test_calendar_and_scope_censoring(self):
        base = {0: two_sellers(), 7: two_sellers()}
        for reason, change in (
            ("noProduct", {7: None}),
            ("absent", {7: {b"a": (99, 2, False, False)}}),
            ("invalid", {7: two_sellers() | {b"a": "conflict"}}),
            ("scope", {7: two_sellers() | {b"a": (99, 0, True, False)}}),
            ("interiorScope", {2: two_sellers() | {b"a": (99, 0, False, True)}}),
        ):
            row = calendar(base | change)
            self.assertEqual(row["censor"][reason], 1)
            self.assertEqual(row["censor"]["started"], 1)
        raw = {0: (0, two_sellers(), 0), 7: (7 * 86400 + 3600, two_sellers(), 0)}
        result = t.report()
        t.panel(result, raw, (0, 7))
        self.assertEqual(result["cohorts"]["cheapest"]["7"]["censor"]["offHour"], 1)

    def test_reversion_and_missing_are_distinct(self):
        start = {i: two_sellers() for i in range(8)}
        row = calendar(start | {3: two_sellers((90, 12))})["complete"]
        t.check_row(row, "complete", 1)
        self.assertEqual(row["pop"]["revertedA"], 1)
        self.assertEqual(row["pop"]["feeA"], 0)
        self.assertEqual(row["pop"]["gapA"], 0)
        row = calendar(start | {3: None})["gaps"]
        t.check_row(row, "gaps", 1)
        self.assertEqual(row["pop"]["gapBoth"], 1)
        self.assertEqual(row["pop"]["revisedBoth"], 0)
        self.assertEqual(row["pop"]["unknownBoth"], 1)

    def test_both_changed_second_try_can_rescue_or_only_improve(self):
        boards = {i: two_sellers() for i in range(7)}
        row = calendar(boards | {7: two_sellers((80, 21), (81, 5))})["complete"]
        t.check_row(row, "complete", 1)
        self.assertEqual(row["stamp"]["miss"], 1)
        self.assertEqual(row["retry"]["hitB"], 1)
        self.assertEqual(row["pop"]["bothFeeRescue"], 1)
        row = calendar(boards | {7: two_sellers((80, 19), (81, 5))})["complete"]
        t.check_row(row, "complete", 1)
        self.assertEqual(row["retry"]["hitA"], 1)
        self.assertEqual(row["retry"]["extraCents"], 13)
        self.assertEqual(row["best"]["hitB"], 1)
        self.assertEqual(row["best"]["seconds"], 1)
        self.assertEqual(row["retry"]["seconds"], 0)

    def test_all_small_prices_versus_exhaustive_cart(self):
        first = ((8, 2), (9, 2))
        for a, b, f, g, missing in product(
            range(7, 12),
            range(7, 12),
            range(5),
            range(5),
            product((False, True), repeat=2),
        ):
            row = t.cases()
            now = ((a, f), (b, g))
            t.review(row, first, now, (f != 2, g != 2), missing)
            cheapest = min(a + f, b + g)
            for name in ("best", "itemBest", "retry", "memoryRetry", "exact"):
                policy = row[name]
                self.assertEqual(policy["hitA"] + policy["hitB"], int(cheapest < 10))
                if policy["hitA"] or policy["hitB"]:
                    selected = a + f if policy["hitA"] else b + g
                    self.assertLess(selected, 10)
                    self.assertEqual(policy["extraCents"], selected - cheapest)
                    if name in ("best", "itemBest", "exact"):
                        self.assertEqual(selected, cheapest)
            if not (missing[0] or f != 2) or not (missing[1] or g != 2):
                self.assertEqual(row["stamp"]["miss"], 0)

    def test_frozen_data(self):
        raw = t.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), t.PIN)
        data = t.json.loads(raw)
        t.validate(data)
        row = data["panels"]["1"]["cohorts"]["matched"]["28"]
        row["complete"]["best"]["dearer"] += 1
        with self.assertRaises(ValueError):
            t.validate(data)


if __name__ == "__main__":
    unittest.main()
