"""Audit round-robin checkout assignments using only the saved batch experiment."""

import copy
import json
import unittest
from collections import Counter
from statistics import median

from optional import catch_batch_order as study
from tools.offerwatch_catch_batch_order import rotate


class Rotation(unittest.TestCase):
    def test_stable_order_wrap_and_copy(self):
        items = ["b", "C.9", "A-B", "z_1"]
        self.assertEqual(rotate(items, "C.9"), ["A-B", "z_1", "b", "C.9"])
        self.assertEqual(rotate(tuple(items), "z_1"), items)
        self.assertEqual(rotate(["solo"], "solo"), ["solo"])
        self.assertEqual(rotate([], "removed"), [])
        returned = rotate(items)
        returned.pop()
        self.assertEqual(items, ["b", "C.9", "A-B", "z_1"])

    def test_only_current_candidates(self):
        for n in range(1, 101):
            items = [str(i) for i in range(n)]
            self.assertEqual(rotate(items, "withdrawn"), items)
            for i, after in enumerate(items):
                expected = [str((i + j + 1) % n) for j in range(n)]
                self.assertEqual(rotate(items, after), expected)
        self.assertEqual(rotate(["a" * 64, "A", "a"], "A"), ["a", "a" * 64, "A"])

    def test_bad_identifiers_and_inputs(self):
        for item in ("", " ", "a,b", "a\n", "a/b", "홍길동", "x" * 65, 1, True, {}, []):
            with self.subTest(item=item):
                with self.assertRaises(ValueError):
                    rotate([item])
                with self.assertRaises(ValueError):
                    rotate(["a"], item)
        for group in (
            "a",
            ["x", "x"],
            None,
            {"a"},
            {"x": 1},
            list(map(str, range(101))),
        ):
            with self.subTest(group=group), self.assertRaises(ValueError):
                rotate(group)

    def test_no_implicit_retry_or_unapproved_visit(self):
        history = study.assign(
            ["a", "b", "c"],
            [[(1, True), (2505, False)], [], [(3, True)]],
            rotating=True,
        )
        self.assertEqual(
            history, {"a": [(1, 1, True)], "b": [(1, 2505, False)], "c": [(3, 3, True)]}
        )
        self.assertEqual(study.assign(["a"], [], rotating=True), {"a": []})
        with self.assertRaises(ValueError):
            study.assign(["a"], [[(1, True), (2, True)]], rotating=True)

    def test_attempts_do_not_guarantee_timely_checks(self):
        # Fixed-width visits can keep putting the same two SKUs at the deadline.
        history = study.assign(
            ["a", "b", "c", "d"], [[(1, True), (2505, False)]] * 4, rotating=True
        )
        summary, first = study.describe(history, 4)
        self.assertEqual(set(first), {"a", "c"})
        self.assertEqual(summary["attempts_range"], [2, 2])
        self.assertEqual(summary["timely_histogram"], [2, 0, 2, 0, 0])

    def test_received_boundary_and_rejection(self):
        def result(ms, status):
            return {"received": 10000 + ms, "response": {"status": status}}

        visits = {
            "slot": 10000,
            "waves": [
                {
                    "reports": [
                        result(2500, "verified"),
                        result(2501, "verified"),
                        result(2500, "late"),
                    ]
                }
            ],
        }
        self.assertEqual(
            list(study.positions(visits)), [(2500, True), (2501, False), (2500, False)]
        )


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(study.shop.FILE.read_bytes())
        cls.result = study.compare(cls.doc)

    def test_independent_offset_oracle(self):
        for method, record in self.result.items():
            visits = [r for r in self.doc["rows"] if r["method"] == method]
            for label in ("fixed", "rotated"):
                offset = 0
                attempts = [0] * 100
                successes = [0] * 100
                first = {}
                for i, row in enumerate(visits, 1):
                    reports = [r for wave in row["waves"] for r in wave["reports"]]
                    for j, r in enumerate(reports):
                        index = (offset + j) % 100
                        attempts[index] += 1
                        lag = r["received"] - row["slot"]
                        if lag <= 2500 and r["response"]["status"] == "verified":
                            successes[index] += 1
                            first.setdefault(index, (i, lag))
                    if label == "rotated":
                        offset += len(reports)
                result = record[label]
                self.assertEqual(sum(attempts), record["attempts"])
                self.assertEqual(4 + 3 * sum(attempts), record["calls"])
                self.assertEqual(sum(successes), record["timely"])
                self.assertEqual(
                    result["timely_histogram"], [successes.count(n) for n in range(5)]
                )
                self.assertEqual(result["zero"], 100 - len(first))
                arrivals = Counter(i for i, _ in first.values())
                self.assertEqual(
                    result["first_by_visit"], [arrivals[n] for n in range(1, 5)]
                )
                self.assertEqual(
                    result["first_within_visit_median_ms"],
                    median(v[1] for v in first.values()),
                )

    def test_all_orders_and_current_delay(self):
        expected = {
            "A": (16, 62, 0, 4),
            "B": (20, 74, 0, 4),
            "C": (40, 99, 0, 4),
            "D": (72, 100, 2, 2),
        }
        for method, (fixed, new, low, gap) in expected.items():
            result = self.result[method]
            self.assertEqual(result["fixed"]["reached"], fixed)
            self.assertEqual(result["rotated"]["reached"], new)
            self.assertEqual(result["first_visit_change"]["same"], fixed)
            self.assertEqual(
                result["round_orders"],
                [
                    {
                        "reached": new,
                        "minimum": low,
                        "max_consecutive_misses": gap,
                        "orders": 24,
                    }
                ],
            )
        self.assertEqual(self.result["D"]["rotated"]["first_by_visit"], [70, 28, 2, 0])
        self.assertEqual(
            self.result["D"]["checks_per_sku_change"],
            {"more": 30, "same": 2, "fewer": 68},
        )
        self.assertEqual(
            self.result["D"]["rotated"]["timely_histogram"], [0, 0, 20, 80, 0]
        )

    def test_inconsistent_evidence_rejected(self):
        doc = copy.deepcopy(self.doc)
        doc["rows"][0]["waves"][0]["reports"][0]["received"] = 0
        with self.assertRaises(ValueError):
            study.compare(doc)
