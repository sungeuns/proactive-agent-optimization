"""Replay private dispatch checks and reject changes to the measured sequence."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from optional import lantern_wave_slot as slot


class DispatchSlot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = slot.load()
        cls.scores = slot.check(cls.doc)

    def test_display_and_independent_cart(self):
        expected = {
            "stable": ("timely", "timely"),
            "restore": ("wrong", None),
            "revoke": (None, None),
            "post": ("wrong", "wrong"),
            "post_revoke": (None, None),
        }
        self.assertEqual(self.scores.keys(), expected.keys())
        for row in self.doc["rows"]:
            kind = row["kind"]
            for mode, outcome in zip(("early", "late"), expected[kind], strict=True):
                with self.subTest(kind=kind, mode=mode):
                    case = row["cases"][mode]
                    score = self.scores[kind][mode]
                    self.assertIs(score["timely"], outcome == "timely")
                    self.assertIs(score["wrong"], outcome == "wrong")
                    price = 302700 if kind in ("restore", "post") else 297700
                    self.assertEqual(case["cart"]["after"]["totals"][-1], 297700)
                    self.assertEqual(case["actual"]["after"]["totals"][-1], price)
                    self.assertGreaterEqual(case["actual"]["start"], case["closed"])
                    if outcome is None:
                        self.assertIsNone(score["gap_ms"])
                        self.assertEqual(score["ms"], 0)
                    else:
                        send = case["lane"]["send"]
                        self.assertGreaterEqual(score["ms"], 500)
                        self.assertEqual(
                            score["gap_ms"], send - case["reads"][-1]["finish"]
                        )

    def test_queue_and_agent_requests(self):
        self.assertEqual(self.doc["orders"], 0)
        self.assertEqual(self.doc["guests"], 25)
        self.assertEqual(self.doc["requests"], 82)
        for row in self.doc["rows"]:
            kind = row["kind"]
            for mode, case in row["cases"].items():
                with self.subTest(kind=kind, mode=mode):
                    skipped = (kind, mode) == ("revoke", "late")
                    self.assertEqual(
                        self.scores[kind][mode]["http"], 4 if skipped else 5
                    )
                    self.assertEqual(len(row["baseline"][mode]["reads"]), 1)
                    self.assertEqual(len(case["reads"]), 1 if skipped else 2)
                    end = case["cart"]["finish"]
                    self.assertGreaterEqual(case["release"], end + 800)
                    if mode == "early":
                        self.assertLess(case["finish"], end + 400)
                    elif not skipped:
                        self.assertGreaterEqual(
                            case["reads"][1]["start"], case["release"]
                        )
                    if kind.startswith("post"):
                        self.assertGreaterEqual(
                            case["event"], max(case["release"], case["finish"])
                        )
                    else:
                        self.assertTrue(end + 400 <= case["event"] < end + 800)
                    self.assertIs(case["checks"][-1][1], "revoke" not in kind)

    def test_check_age_and_cost_of_waiting_are_distinct(self):
        for kind, early, late in [
            ("stable", (675, 3), (4, 165)),
            ("restore", (638, 2), (None, None)),
            ("revoke", (None, None), (None, None)),
            ("post", (913, 233), (299, 421)),
            ("post_revoke", (None, None), (None, None)),
        ]:
            for mode, expected in (("early", early), ("late", late)):
                with self.subTest(kind=kind, mode=mode):
                    score = self.scores[kind][mode]
                    self.assertEqual(
                        (score["gap_ms"], score["from_release_ms"]), expected
                    )

    def reject(self, path, value):
        doc = deepcopy(self.doc)
        node = doc
        for key in path[:-1]:
            node = node[key]
        self.assertNotEqual(node[path[-1]], value)
        node[path[-1]] = value
        with self.assertRaises(RuntimeError):
            slot.check(doc)

    def test_timing_consent_and_rollback_evidence(self):
        cases = self.doc["rows"][1]["cases"]
        for index, mode, path, value in [
            (1, "early", ("event",), cases["early"]["cart"]["finish"] + 399),
            (1, "late", ("release",), cases["late"]["cart"]["finish"] + 799),
            (1, "late", ("restore", "limit"), 0),
            (1, "late", ("reset", "limit"), 2),
            (2, "late", ("checks", -1, 1), True),
            (3, "early", ("event",), 0),
            (4, "early", ("checks", -1, 1), True),
        ]:
            with self.subTest(index=index, mode=mode, path=path):
                self.reject(("rows", index, "cases", mode, *path), value)

    def test_accounting_and_duplicate_evidence(self):
        for field in ("requests", "guests", "orders"):
            with self.subTest(field=field):
                self.reject((field,), self.doc[field] + 1)
        for path, value in [
            (("candidate", "krw"), 302700),
            (("actual", "after", "totals", -1), 302700),
            (("lane", "ms"), 1),
            (("reads",), []),
            (("repeat",), "closed"),
        ]:
            with self.subTest(path=path):
                self.reject(("rows", 0, "cases", "early", *path), value)


if __name__ == "__main__":
    unittest.main()
