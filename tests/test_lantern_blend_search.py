"""Verify reproducible choices and recorded work, without timing pass thresholds."""

import hashlib
import json
import sys
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_blend_search as s

PIN = "190c59a2f9be003bffc0a00760dfaa2b5e66144ae081faefd0521dd8b68baaf2"


class SearchReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = s.FILE.read_bytes()
        cls.doc = json.loads(cls.raw)
        cls.rows = s.check(cls.doc)

    def test_archive_and_medians(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), PIN)
        self.assertEqual(len(self.rows), 110)
        for row in self.doc["rows"]:
            key = row["n"], row["case"], row["stage"]
            actual = self.rows[key]
            a, b = (sorted(v)[4] for v in row["ns"])
            self.assertEqual(len(row["ns"][0]), 9)
            self.assertAlmostEqual(actual[0], a / row["loops"] / 1000)
            self.assertAlmostEqual(actual[1], b / row["loops"] / 1000)
            self.assertAlmostEqual(actual[2], a / b)

    def test_first_middle_last_and_no_eligible_pair(self):
        for n in s.SIZES:
            pairs = n * (n - 1)
            expected = {
                "top": (1, [0, 1]),
                "last": (pairs, [n - 1, n - 2]),
                "over": (pairs, None),
            }
            for case, (visited, rank) in expected.items():
                row, _ = s.prepare(n, case, "search")
                self.assertEqual((row["visited"], row["rank"]), (visited, rank))
            row, _ = s.prepare(n, "middle", "search")
            self.assertEqual(row["rank"][0], n // 2)
            row, _ = s.prepare(n, "subset", "search")
            active = (n + 1) // 2
            self.assertEqual(row["visited"], active * (active - 1))
            self.assertEqual(row["hits"], int(n > 2))

    def test_same_choice_under_caps_and_changed_membership(self):
        for n, case, cap in product(s.SIZES, s.CASES, (0, 2)):
            plan, offer = s.fixture(n, case, cap)
            prices = {pid: price for pid, _, price, flag in offer["items"] if flag}
            approved = [
                (i, j)
                for i, w in enumerate(plan.watches)
                if w.item in prices
                for j, v in enumerate(plan.watches)
                if i != j and v.item in prices
                if prices[w.item] * 2 + prices[v.item]
                <= w.ceiling + (15000 if cap == 0 else 10000)
            ]
            top = min(approved, default=None)
            self.assertEqual(s.direct(plan, offer, cap), top)
            self.assertEqual(s.b.best(plan, offer, cap), top)
            self.assertEqual(s.reference(plan, offer)[1], len(approved))

    def test_equivalent_parsing_generation_and_search_calls(self):
        for stage, parses, generates, searches in (
            ("search", 0, 0, 1),
            ("read", 1, 0, 1),
            ("render", 1, 1, 1),
            ("path", 4, 0, 3),
        ):
            _, run = s.prepare(20, "last", stage)
            for method in (s.direct, s.b.best):
                with (
                    patch.object(s.t, "parse", wraps=s.t.parse) as parse,
                    patch.object(s.t, "render", wraps=s.t.render) as render,
                ):
                    calls = []

                    def count(plan, offer, cap, fn=method, log=calls):
                        log.append(cap)
                        return fn(plan, offer, cap)

                    self.assertEqual(run(count), (19, 18))
                    self.assertEqual(len(calls), searches)
                    self.assertEqual(parse.call_count, parses)
                    # The canonical reader always serializes once per parse.
                    self.assertEqual(render.call_count, parses + generates)
                    self.assertEqual(calls, [2, 2, 0] if stage == "path" else [0])

    def test_equal_repetitions_and_alternation(self):
        calls = []
        with patch.object(s, "thread_time_ns", side_effect=range(36)):
            times = s.measure(calls.append, 2)
        self.assertEqual(times, [[1] * 9, [1] * 9])
        self.assertEqual(calls[:6], [s.direct] * 3 + [s.b.best] * 3)
        for i in range(9):
            block = [s.direct] * 2 + [s.b.best] * 2
            self.assertEqual(
                calls[6 + 4 * i : 10 + 4 * i], block[::-1] if i % 2 else block
            )

    def test_reject_changed_source_rows_boolean_and_missing_iterations(self):
        for field, value in (
            ("visited", True),
            ("loops", 2),
            ("rank", [1, 0]),
            ("ns", [[1] * 9, [2] * 8]),
            ("ns", [[True] * 9, [1] * 9]),
        ):
            doc = deepcopy(self.doc)
            doc["rows"][0][field] = value
            with self.assertRaises(ValueError):
                s.check(doc)
        doc = deepcopy(self.doc)
        doc["sources"].clear()
        with self.assertRaises(ValueError):
            s.check(doc)


if __name__ == "__main__":
    unittest.main()
