import json
import random
import unittest
from collections import Counter
from datetime import date
from itertools import pairwise
from unittest.mock import patch

from optional import catch_renew_firstbadge_keep as base
from optional import catch_renew_firstbadge_keep_strict as real


def naive(prices, start, end, cap):
    """Scan the segment literally, using only prices available through the end."""
    window = prices[start : end + 1]
    result = Counter()
    if None in window:
        result["unknown"] = 1
        return result
    result["known"] = 1
    entries = sum(a > cap >= b for a, b in pairwise(window))
    result["entries"] = entries
    current = window[-1]
    active = current <= cap and bool(entries)
    result["ended"] = entries - int(active)
    if current > cap:
        return result
    history = []
    for day in range(end, -1, -1):
        if prices[day] is None:
            break
        history.append((day, prices[day]))
    changes = [history[0]]
    peaks = [history[0]]
    for r in history[1:]:
        if changes[-1][1] != r[1]:
            changes.append(r)
        if r[1] > peaks[-1][1]:
            peaks.append(r)
    blind = max(n for _, n in peaks[:5]) > cap
    if not active:
        result["stable"] = 1
        result["old_peak_false"] = int(blind)
        result["cheaper_false"] = int(current < window[0])
        return result
    result["eligible"] = 1
    if window[0] > cap:
        result["direct"] = 1
        return result
    result["repeat"] = 1
    result["old_peak_found"] = int(blind)
    result["exact"] = int(current == window[0])
    result["cheaper_found"] = int(current < window[0])
    for method, items in [("days", history), ("changes", changes), ("peaks", peaks)]:
        required = next(
            i for i, (day, n) in enumerate(items, 1) if day > start and n > cap
        )
        result[method, required] = 1
    return result


def evaluate(prices, start, end, cap):
    book = {"test": Counter()}
    base.count(prices, cap, {"test": [(start, end)]}, book)
    return book["test"]


class Retention(unittest.TestCase):
    def test_registration_uses_september_only(self):
        def row(code, price="10.00", name="plain", offer=""):
            return [
                "food",
                "fruit",
                "apple",
                code,
                "brand",
                name,
                "store",
                price,
                offer,
            ]

        def archive(folder, month):
            if month == "202609":
                for day in range(1, 25):
                    rows = [
                        row("kept", "10.00" if day <= 12 else "20.00"),
                        row("changed", name="new" if day == 24 else "plain"),
                    ]
                    if day < 24:
                        rows.append(row("short"))
                    yield date(2026, 9, day), rows
            if month == "202610":
                yield date(2026, 10, 1), [row("kept"), row("short"), row("new")]
                yield date(2026, 10, 2), [row("kept"), row("kept")]
                yield date(2026, 10, 3), [row("kept", name="different")]
                yield date(2026, 10, 4), [row("kept", "0.00")]
                yield date(2026, 10, 6), [row("kept", "10.55", offer="2 for $15.00")]
            if month == "202611":
                yield date(2026, 11, 30), [row("kept", "1.00")]

        with patch.object(base.src.hk, "csv_days", archive):
            meta, values = base.src.panel(None, 2026)
        self.assertEqual(meta["registered"], 1)
        self.assertEqual(meta["usable_days"], 3)
        self.assertEqual(meta["test"]["identity_skips"], 1)
        self.assertEqual(meta["test"]["duplicates"], 1)
        ((median, days),) = values
        self.assertEqual(median, 1000)
        self.assertEqual(days[:6], [1000, None, None, None, None, 1055])
        self.assertEqual(days[-1], 100)

    def test_revision_reset_and_return(self):
        prices = [110, 90, None, 90, 90, 120, 90, 90]
        history = real.history(prices)
        self.assertEqual(history[2], None)
        self.assertEqual(history[4], (3, 1, (90,)))
        self.assertEqual(history[7], (3, 3, (90, 120, 90)))
        group = {"x": {k: Counter() for k in base.DEPTHS}}
        real.classify(
            prices, 100, history, {"x": [(1, 7), (4, 7), (6, 7)]}, base.DEPTHS, group
        )
        self.assertEqual(group["x"][2]["known"], 2)
        self.assertEqual(group["x"][2]["held"], 1)
        self.assertEqual(group["x"][2]["witness_repeat"], 1)
        self.assertEqual(group["x"][3]["repeat"], 1)

    def test_randomized_reference(self):
        rng = random.Random(355)
        for _ in range(6000):
            size = rng.randint(2, 61)
            cap = rng.randint(1, 15)
            prices = [
                rng.randint(1, 15) if rng.randrange(100) > 3 else None
                for _ in range(size)
            ]
            i, j = sorted(rng.sample(range(size), 2))
            actual = evaluate(prices, i, j, cap)
            self.assertEqual(actual, naive(prices, i, j, cap))
            base.verify_row(base.report(actual), 1)

    def test_no_lookahead(self):
        start = [10, 10, 15, 15, 13, 9, 8]
        expected = evaluate(start, 1, 6, 10)
        for suffix in ([99999], [None, None], [1, 2, 1], [13, 10000, 9]):
            self.assertEqual(evaluate(start + suffix, 1, 6, 10), expected)

    def test_gaps_and_expiration(self):
        self.assertEqual(evaluate([9, 13, None, 9], 0, 3, 10), {"unknown": 1})
        out = evaluate([10, 20, 10, 22, 8, 19, 9, 13], 0, 7, 10)
        self.assertEqual((out["entries"], out["ended"], out["eligible"]), (3, 3, 0))
        out = evaluate([10, 20, 10, 22, 8, 19, 9, 13], 0, 6, 10)
        self.assertEqual((out["entries"], out["ended"], out["repeat"]), (3, 2, 1))

    def test_kept_amounts(self):
        result = base.report(
            evaluate([90, 110, 99, 99, 99, 95, 95, 95, 95, 95], 0, 9, 100)
        )
        self.assertEqual(
            [r["required"] for r in result["keep"].values()],
            [{"9": 1}, {"3": 1}, {"3": 1}],
        )
        stale = evaluate([140, 100, 99, 100], 1, 3, 100)
        self.assertEqual((stale["stable"], stale["old_peak_false"]), (1, 1))

    def test_counterexample(self):
        # Five retained changes can omit the only over-cap price.
        result = base.report(evaluate([10, 15, 10, 9, 8, 7, 6], 0, 6, 10))
        for mode in base.MODES:
            self.assertEqual(result["keep"][mode]["hits"]["5"], 0)
        self.assertEqual(result["repeat"], 1)
        self.assertEqual(result["cheaper_found"], 1)

    def test_badge(self):
        raw = [80, 81, 80, 130, 80, 81]
        group = {"x": {k: Counter() for k in base.DEPTHS}}
        real.classify(
            raw, 100, real.history(raw), {"x": [(0, 5), (1, 4)]}, base.DEPTHS, group
        )
        self.assertEqual([g["repeat"] for g in group["x"].values()], [0, 0, 1, 2])
        self.assertEqual(
            [g["witness_repeat"] for g in group["x"].values()], [1, 2, 2, 2]
        )
        self.assertEqual([g["unresolved"] for g in group["x"].values()], [1, 0, 0, 0])

    def test_frozen(self):
        doc = base.frozen()
        actual = real.frozen(doc, base)
        self.assertEqual(len(doc["years"]), 3)
        self.assertEqual(doc["total"]["95"]["7"]["repeat"], 1964)
        self.assertEqual(actual["total"]["95"]["7"]["3"]["witness_repeat"], 1964)
        self.assertEqual(sum(base.VARIABLE), 60)

    def test_corruption(self):
        correct = base.frozen()
        doc = json.loads(base.OUT.read_bytes())
        doc["total"]["95"]["7"]["ended"] += 1
        with self.assertRaises(ValueError):
            base.validate(doc)
        strict = json.loads(real.OUT.read_bytes())
        strict["years"]["2025"]["95"]["7"]["5"]["repeat"] += 1
        with self.assertRaises(ValueError):
            real.validate(strict, correct, base)
        strict = json.loads(real.OUT.read_bytes())
        strict["functions"] = "stale"
        with self.assertRaises(ValueError):
            real.validate(strict, correct, base)
