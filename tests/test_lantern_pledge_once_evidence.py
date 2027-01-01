"""Paired display trials, including the one ambiguous opening frame."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_pledge_once as study


class PledgeOnceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = [study.load(repeat=repeat) for repeat in (False, True)]
        cls.scores = [study.check(doc) for doc in cls.docs]

    def test_paired_interventions_and_traffic(self):
        for doc, score in zip(self.docs, self.scores, strict=True):
            self.assertEqual(
                (doc["requests"], doc["guests"], doc["orders"]), (68, 18, 0)
            )
            self.assertEqual(sum(r["verified"]["extra"] for r in score.values()), 5)
            self.assertEqual(sum(r["brief"]["extra"] for r in score.values()), 5)
            self.assertEqual(sum(r["strict"]["miss"] for r in score.values()), 2)
            self.assertEqual(score["immediate"]["brief"]["hit"], 1)
            self.assertEqual(score["delay"]["brief"]["miss"], 1)
            self.assertEqual(score["post"]["verified"]["wrong"], 1)
            self.assertEqual(sum(r["brief"]["wrong"] for r in score.values()), 0)

    def test_first_trace_not_discarded(self):
        first, second = self.scores
        self.assertEqual(
            (first["delay"]["verified"]["unknown"], first["delay"]["verified"]["hit"]),
            (1, 0),
        )
        self.assertEqual(
            (
                second["delay"]["verified"]["unknown"],
                second["delay"]["verified"]["hit"],
            ),
            (0, 1),
        )
        lane = self.docs[0]["rows"][3]["lanes"]["verified"]
        self.assertEqual(lane["ms"], 662)
        self.assertEqual([x[1] for x in lane["samples"]].count("other"), 1)
        self.assertEqual(lane["samples"][0][1], "other")

    def test_cart_open_requires_a_new_decision(self):
        for doc in self.docs:
            for row in doc["rows"]:
                if row["opened"]:
                    self.assertEqual(row["opened"]["result"]["totals"][-1], 302700)
                    self.assertEqual(row["opened"]["return"], "over")
                if row["stopped"]:
                    self.assertIsNone(row["private"])
                    self.assertIsNone(row["opened"])
                    self.assertTrue(
                        all(x["send"] is None for x in row["lanes"].values())
                    )

    def test_read_stamp_withdrawal_and_price_tamper(self):
        for path, value in [
            ((0, "extra", "repeat"), "ready"),
            ((1, "extra", "read", "result", "totals", 3), 297700),
            ((2, "now"), self.docs[0]["rows"][2]["extra"]["stamp"] + 299),
            ((3, "lanes", "verified", "different"), False),
            ((4, "extra", "checks", 0, 1), True),
            ((5, "stopped"), 0),
            ((2, "private", "result", "totals", 3), 297700),
            ((0, "opened", "return"), "within"),
            ((0, "permit", "allow"), True),
        ]:
            with self.subTest(path=path):
                doc = deepcopy(self.docs[0])
                obj = doc["rows"]
                for key in path[:-1]:
                    obj = obj[key]
                self.assertNotEqual(obj[path[-1]], value)
                obj[path[-1]] = value
                with self.assertRaises(RuntimeError):
                    study.check(doc)


if __name__ == "__main__":
    unittest.main()
