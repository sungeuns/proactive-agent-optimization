"""Replay the local crash evidence without starting workers or opening databases."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256
from unittest.mock import patch

from optional import catch_renew_lotkeep_crash as lab


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.OUT.read_bytes())

    def test_offline_replay(self):
        self.assertEqual(
            sha256(lab.OUT.read_bytes()).hexdigest(),
            "0b037b4a1789ba98232a606b38288d19027e9cf6332cad450e81b48dac2610fb",
        )
        with (
            patch.object(lab, "batch", side_effect=AssertionError),
            patch.object(lab.keep, "connect", side_effect=AssertionError),
        ):
            lab.verify(self.data)
        self.assertEqual(lab.encode(self.data), lab.OUT.read_bytes())

    def test_every_exit_at_a_known_boundary(self):
        runs = 0
        for experiment in self.data["journals"].values():
            for case, pair in experiment["crashes"].items():
                with self.subTest(case=case):
                    self.assertEqual(pair["prepared"]["exit"], 71)
                    self.assertEqual(pair["committed"]["exit"], 72)
                    self.assertEqual(
                        pair["prepared"]["before"], pair["prepared"]["afterExit"]
                    )
                    self.assertNotEqual(
                        pair["committed"]["before"], pair["committed"]["afterExit"]
                    )
                    if case not in ("lostMiddle", "expiredGap"):
                        self.assertEqual(
                            pair["prepared"]["final"], pair["committed"]["final"]
                        )
                    runs += 2
        self.assertEqual(runs, 32)

    def test_no_duplicate_event_even_when_the_reply_was_lost(self):
        for record in self.data["journals"].values():
            for name in ("readerGap", "readerReturn"):
                case = record["crashes"][name]
                self.assertEqual(
                    case["prepared"]["retry"]["changed"], ["peer", "target"]
                )
                self.assertEqual(case["committed"]["retry"]["changed"], [])
                for row in case.values():
                    self.assertEqual(row["retry"]["inbox"], ["peer", "target"])
                    for stage in ("duplicate", "reopen", "repeat"):
                        self.assertEqual(row[stage]["changed"], [])
                        self.assertEqual(row[stage]["inbox"], ["peer", "target"])

    def test_unreplayed_input_and_deadline(self):
        for record in self.data["journals"].values():
            lost = record["crashes"]["lostMiddle"]
            self.assertEqual(lost["prepared"]["reopen"]["changed"], [])
            self.assertEqual(lost["committed"]["reopen"]["changed"], ["peer", "target"])
            for row in record["crashes"]["expiredGap"].values():
                self.assertEqual(row["reopen"]["result"], "expired")
                self.assertEqual(row["final"]["entries"], {})

    def test_race_order_and_independent_peer(self):
        for record in self.data["journals"].values():
            races = record["races"]
            self.assertEqual(races["same"]["targetInReplies"], 8)
            self.assertEqual(races["same"]["changed"], ["peer", "target"])
            self.assertEqual(races["cancelFirst"]["changed"], ["peer"])
            self.assertEqual(races["returnFirst"]["withdrawn"], ["target"])
            for name in ("returnFirst", "cancelFirst", "mixed"):
                self.assertEqual(races[name]["final"]["entries"], {"peer": 3})
                self.assertEqual(races[name]["nextState"]["entries"], {"peer": 5})
                self.assertEqual(races[name]["nextState"]["removed"], ["target"])

    def test_corrupt_or_missing_results_rejected(self):
        for issue in ("source", "duplicate", "reactivation", "stage"):
            data = deepcopy(self.data)
            run = data["journals"]["delete"]
            if issue == "source":
                data["sourceSha256"].clear()
            elif issue == "duplicate":
                run["crashes"]["readerGap"]["committed"]["retry"]["changed"].append(
                    "target"
                )
            elif issue == "reactivation":
                run["races"]["mixed"]["nextState"]["entries"]["target"] = 5
            else:
                del run["crashes"]["cancel"]["prepared"]
            with self.subTest(issue=issue), self.assertRaises(AssertionError):
                lab.verify(data)


if __name__ == "__main__":
    unittest.main()
