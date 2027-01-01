"""Prove which starts are identifiable without hidden prices or another read."""

import unittest
from collections import defaultdict
from copy import deepcopy
from itertools import product
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_spare_origin as origin


class StartEvidence(unittest.TestCase):
    def test_every_path_consistent_with_the_same_received_evidence(self):
        for gap in range(1, 9):
            possible = defaultdict(set)
            for row in product((99, 100, 101), repeat=gap + 1):
                crossings = [i + 2 for i in range(gap) if row[i] > 100 >= row[i + 1]]
                actual = crossings[-1] if crossings and row[-1] <= 100 else None
                possible[row[0], row[-2], row[-1]].add(actual)
            for evidence, starts in possible.items():
                results = origin.infer(*evidence, 100, 1, gap + 1)
                if None in starts:
                    self.assertNotIn("guarded", results)
                else:
                    self.assertIn("guarded", results)
                    expected = next(iter(starts)) if len(starts) == 1 else None
                    self.assertEqual(results["guarded"], expected)
                self.assertEqual("union" in results, "guarded" in results)

    def test_indistinguishable_histories_and_inclusive_boundary(self):
        # 101, 101, 100, 99 and 101, 100, 100, 99 have different starts.
        self.assertEqual(
            origin.infer(101, 100, 99, 100, 5, 8),
            {
                "current": None,
                "union": None,
                "guarded": None,
            },
        )
        self.assertEqual(origin.infer(101, 100, 99, 100, 5, 7)["guarded"], 6)
        self.assertEqual(origin.infer(99, 101, 100, 100, 5, 7)["guarded"], 7)
        self.assertEqual(origin.infer(100, 100, 99, 100, 5, 9), {})
        with self.assertRaises(ValueError):
            origin.infer(99, 101, 100, 100, 5, 6)

    def test_rotating_offset_and_longer_than_four_lost_ticks(self):
        # A single affordable run starts at 10 and is still alive at 15.
        rows = tuple((100 if t >= 10 else 101,) + (101,) * 9 for t in range(1, 26))
        for index in (0, 4, 14):
            data = {k: origin.blank() for k in origin.ab.TIMINGS}
            origin.score(data, rows, (100,) * 10, index)
            tenth = data["tenth"]["arms"]
            self.assertEqual(tenth["guarded"]["exact_proof"], 1)
            self.assertEqual(tenth["pair"]["found"], int(index == 0))
            burst = data["burst"]["arms"]
            self.assertEqual(burst["guarded"]["unproven"], 1)
            self.assertEqual(burst["tail4"]["avoidable"], 1)
            self.assertEqual(burst["current"]["bytes"], 20 * 28)
            self.assertEqual(burst["guarded"]["bytes"], 20 * 38)

    def test_original_pixels_and_pinned_field_without_source_exports(self):
        with patch.object(origin.f, "blocks", side_effect=AssertionError):
            doc = origin.read()
        screen = doc["screen"]
        self.assertEqual(
            tuple(
                screen[k]
                for k in ("eligible", "timely", "union_proven", "guarded_proven", "raw")
            ),
            (14, 12, 9, 12, 720),
        )
        for mask, expected in {
            "all": (0, 19603, 19603, 19603, 19603, 19603),
            "tenth": (391, 18970, 17682, 19212, 19212, 19212),
            "burst": (2242, 16705, 14528, 16963, 14528, 16362),
        }.items():
            data = origin.totals(doc, mask)
            arms = data["arms"]
            self.assertEqual((data["groups"], data["episodes"]), (3561, 19603))
            self.assertEqual(
                (
                    data["unreachable"],
                    arms["current"]["found"],
                    arms["union"]["exact_proof"],
                    arms["guarded"]["found"],
                    arms["guarded"]["exact_proof"],
                    arms["tail4"]["exact_proof"],
                ),
                expected,
            )
            self.assertEqual(
                [arms[k]["bytes"] for k in origin.ARMS],
                [2706040, 4130100, 4130100, 4130100, 2441411],
            )
            for row in arms.values():
                self.assertEqual(row["wrong"] + row["duplicates"], 0)
                self.assertEqual(row["avoidable"] + data["unreachable"], row["missed"])

    def test_edited_proof_count_and_modified_pin(self):
        doc = origin.read()
        changed = deepcopy(doc)
        changed["panels"]["dec25"]["burst"]["arms"]["guarded"]["exact_proof"] += 1
        with self.assertRaises(ValueError):
            origin.check(changed)
        source = Mock()
        source.read_bytes.return_value = origin.q.canonical(changed)
        with patch.object(origin, "FILE", source), self.assertRaises(ValueError):
            origin.read()
