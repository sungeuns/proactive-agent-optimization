"""Differential checks for shipping rule candidate and newly eligible selection."""

import json
import random
import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import rule_match_bench as bench
from tools import rule_match as lib
from tools.basket_choice import estimate

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = json.loads((ROOT / "examples/rules/match.json").read_bytes())
RULE = SAMPLE["rules"][0]


def expected(watches, rule):
    return {
        i
        for i, row in enumerate(watches)
        if row is not None and estimate(row[0], row[1], rule)["use"] <= row[2]
    }


class MatchTests(unittest.TestCase):
    def test_full_and_delta_exhaustive(self):
        rows = [(p, d, c) for p in range(2, 9) for d in range(1, p) for c in range(15)]
        rules = [
            {"before_coupon": b, "minimum": m, "fee": f}
            for b, m, f in product([False, True], range(11), range(8))
        ]
        index = lib.Index(rows)
        answers = [expected(rows, r) for r in rules]
        self.assertEqual(len(rows), 420)
        self.assertEqual(len(rules) ** 2, 30976)
        for r, want in zip(rules, answers, strict=True):
            self.assertEqual(index.match(r), want)
            for prev, old in zip(rules, answers, strict=True):
                self.assertEqual(index.entered(prev, r), want - old)

    def test_ties_are_distinct_and_inputs_copied(self):
        row = [100000, 10000, 100000]
        watches = [row, row, [25000, 5000, 0]]
        idx = lib.Index(iter(watches))
        row.clear()
        watches.clear()
        new = RULE | {"before_coupon": True}
        self.assertEqual(idx.match(RULE), set())
        self.assertEqual(idx.entered(RULE, new), {0, 1})
        idx.match(new).clear()
        self.assertEqual(idx.match(new), {0, 1})
        self.assertFalse(lib.Index([]).match(RULE))
        self.assertEqual(lib.Index([(5, 4, 0)]).match(RULE | {"fee": 0}), set())

    def test_overflow_matches_cart_limit_even_for_filtered_rows(self):
        mx = lib.MAX_MONEY
        for p, d, c in [
            (mx, 1, 0),
            (mx, 1, mx),
            (mx - 1, 1, mx),
            (mx - 3, mx - 4, mx),
            (3, 1, 42),
        ]:
            idx = lib.Index([(p, d, c)])
            for b, m, f in product(
                (True, False), (0, 3, mx - 2, mx), (0, 1, 2, mx - 2, mx)
            ):
                rule = {"before_coupon": b, "minimum": m, "fee": f}
                try:
                    oracle = expected([(p, d, c)], rule)
                except ValueError:
                    with self.assertRaises(ValueError):
                        idx.match(rule)
                    with self.assertRaises(ValueError):
                        idx.entered(rule, RULE)
                    with self.assertRaises(ValueError):
                        idx.entered(RULE, rule)
                else:
                    self.assertEqual(oracle, idx.match(rule))

    def test_reject_unsupported_input(self):
        for source in (
            None,
            True,
            123,
            "",
            b"",
            {},
            set(),
            frozenset(),
            [[1]],
            [(2, 2, 1)],
            [(2, 0, 1)],
            [(2, 1, -1)],
            [(2, 1, 1, 2)],
        ):
            with self.assertRaises(ValueError):
                lib.Index(source)
        with patch.object(lib, "MAX_WATCHES", 2):
            lib.Index([(3, 1, 2)] * 2)
            with self.assertRaises(ValueError):
                lib.Index(iter([(3, 1, 2)] * 3))
        for i in range(3):
            for value in [1.0, None, True, False, lib.MAX_MONEY + 1]:
                row = [100, 1, 99]
                row[i] = value
                with self.assertRaises(ValueError):
                    lib.Index([row])
        idx = lib.Index([])
        for bad in (
            None,
            [],
            {},
            RULE | {"active": False},
            RULE | {"minimum": True},
            RULE | {"fee": -1},
            RULE | {"before_coupon": 1},
        ):
            with self.assertRaises(ValueError):
                idx.match(bad)

    def test_local_changes_and_stop(self):
        rows = bench.group(72)
        edits = lib.Edits(rows)
        direct = bench.LiveScan(rows)
        bounded = bench.Bounded(rows)
        known = bench.KnownAfter(rows)
        rng = random.Random(137)
        for step in range(500):
            i = rng.randrange(len(rows))
            if rows[i] is None or step % 19 == 0:
                value = None
            else:
                value = [100000, rng.choice([1, 10000]), rng.choice([0, 95000, 200000])]
            for checker in (edits, direct, bounded, known):
                checker.replace(i, value)
            rows[i] = value
            rule = {
                "before_coupon": step % 2 == 0,
                "minimum": rng.choice([100000, 90000, 155300]),
                "fee": rng.choice([0, 14850, 15000]),
            }
            for checker in (edits, direct, bounded, known):
                self.assertEqual(checker.match(rule), expected(rows, rule))
        edits.replace(0, None)
        edits.replace(0, None)
        with self.assertRaises(ValueError):
            edits.replace(0, [100000, 10000, 100000])
        for i in [-1, 1.0, len(rows), True]:
            with self.assertRaises(ValueError):
                edits.replace(i, None)

    def test_failed_replacement_keeps_latest_value(self):
        edits = lib.Edits([(100000, 10000, 100000)])
        patch_row = [20000, 1, 150000]
        edits.replace(0, patch_row)
        patch_row.clear()
        with self.assertRaises(ValueError):
            edits.replace(0, [0, 0, 0])
        self.assertEqual(edits.match(RULE), {0})
        edits.replace(0, [lib.MAX_MONEY - 1, 1000, 0])
        with self.assertRaises(ValueError):
            edits.match(RULE | {"minimum": lib.MAX_MONEY})

    def test_synthetic_file(self):
        self.assertEqual(
            [x["candidates"] for x in lib.replay(SAMPLE)["snapshots"]], [1, 2, 3, 4, 1]
        )
        for change in [
            {"extra": 1},
            {"active_rule": 1},
            {"synthetic_approved": False},
            {"rules": [RULE] * 513},
            {"watches": [(5, 4, 1)] * 4000, "rules": [RULE] * 510},
        ]:
            with self.assertRaises(ValueError):
                lib.replay(SAMPLE | change)
        with TemporaryDirectory() as path:
            file = Path(path) / "input.json"
            file.write_text(json.dumps(SAMPLE))
            args = [sys.executable, "-B", "-m", "tools.rule_match", file]
            self.assertEqual(
                json.loads(subprocess.check_output(args, cwd=ROOT)), lib.replay(SAMPLE)
            )
            for bad in (
                '{"dummy_secret":0,' + json.dumps(SAMPLE)[1:],
                '{"watches":[],' + json.dumps(SAMPLE)[1:],
                '{"rules": NaN}',
            ):
                file.write_text(bad)
                p = subprocess.run(args, cwd=ROOT, capture_output=True, check=False)
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(p.stdout, b"")
                self.assertNotIn(b"dummy_secret", p.stderr)

    def test_cpu_correctness_and_semantic_drift(self):
        report = bench.check(json.loads(bench.REPORT.read_bytes()))
        self.assertEqual(len(report["carts"]), 15)
        for k in ("price", "coupon"):
            self.assertGreater(report["stale"][k]["missed"], 0)
            self.assertGreater(report["stale"][k]["unnecessary"], 0)
        for size in bench.SIZES[:2]:
            watches = bench.group(size)
            for key in bench.GROUPS:
                results = bench.accuracy(watches, key, bench.sequence(key))
                self.assertEqual(results, report["zones"][str(size)][key]["counts"])
        with self.assertRaises(ValueError):
            bench.Fixed([(25, 1, 30)]).match(RULE | {"before_coupon": True})
        with self.assertRaises(ValueError):
            bench.Fixed([(25, 1, 30)]).entered(RULE, RULE | {"fee": 1})

    def test_edits_results_and_bound_fallback(self):
        for path, variants in [
            (bench.LONG, bench.LONG_METHODS),
            (bench.KNOWN, bench.KNOWN_METHODS),
        ]:
            report = bench.check_follow(json.loads(path.read_bytes()), variants)
            for mode, size in [("rare", 406649), ("mixed", 1873657)]:
                self.assertEqual(report[mode]["first"], 68)
                self.assertEqual(report[mode]["candidates"], size)
        known = bench.KnownAfter([(156000, 10000, 146000)])
        old = {"minimum": 155300, "fee": 14850, "before_coupon": False}
        self.assertEqual(known.match(old), set())
        self.assertEqual(known.match(old | {"before_coupon": True}), {0})
        self.assertEqual(known.match(old | {"minimum": 146000}), {0})
        self.assertEqual(known.match(old | {"fee": 0}), {0})

    def test_cost_break_even_includes_first_match(self):
        raw = {
            "index": [{"build": [130, 130], "initial": [40, 40], "full": [64, 64]}],
            "scan": [{"build": [100, 100], "initial": [10, 10], "full": [128, 128]}],
        }
        self.assertEqual(bench.comparison(raw, "full")["break_even"], 61)
        self.assertIsNone(
            bench.comparison(raw, "full", alternative="index")["break_even"]
        )


if __name__ == "__main__":
    unittest.main()
