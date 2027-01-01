"""Inspect real price-order groups and adversarial variants of a seller packet."""

import json
import unittest
from collections import Counter
from unittest.mock import patch

from optional import catch_renew_serbia_packet as replay


class SerbiaPackets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(replay.FILE.read_bytes())

    def test_archived_rank_fixture_replays_exactly(self):
        s = replay.verify(self.doc)
        self.assertEqual(
            [s[k] for k in ("complete", "stable", "checked")], [4226, 2403, 16904]
        )
        self.assertEqual([s[f"found{i}"] for i in range(4)], [1567, 1459, 1312, 0])
        self.assertEqual(
            [s["same"], s["stable_hit"], s["stable_same"]], [610, 899, 382]
        )
        self.assertEqual(
            self.doc["bytes"]["strict"]["main"],
            {"batches": 46, "csv": 950139, "packet": 143112},
        )

    def test_price_groups_have_no_raw_keys(self):
        for windows in self.doc["ordinal_groups"].values():
            for window, blocks in windows.items():
                a, b = replay.lab.WINDOWS[window]
                for groups in blocks:
                    for path, count in groups:
                        self.assertEqual(len(path), b - a + 1)
                        self.assertTrue(count > 0)
                        self.assertTrue(all(0 < q <= p <= 10 for p, q in path))
                        self.assertEqual(replay.ordinal(path), tuple(map(tuple, path)))
                        self.assertLess(path[0][1], path[0][0])

    def test_corrupt_group_not_accepted(self):
        changed = json.loads(replay.FILE.read_bytes())
        changed["ordinal_groups"]["metro"]["main"][0][0][1] += 1
        with self.assertRaises(ValueError):
            replay.verify(changed)

    def test_identical_candidate_count_different_identity_fails(self):
        paths = [[(10, 7), (10, 10), (10, 7)], [(10, 7), (10, 7), (10, 7)]]
        swapped = {"products": 2, "status": "replay", "check": ["P001"]}
        with (
            patch.object(replay.transport, "inspect", return_value=swapped),
            self.assertRaises(ValueError),
        ):
            replay.measure(paths, [(10, 11), (20, 21), (30, 31)], Counter(), Counter())

    def test_latest_regular_can_reverse_an_earlier_qualification(self):
        times = [(10, 11), (20, 21), (30, 31), (40, 41)]
        paths = [
            [(10, 7), (10, 10), (6, 6), (10, 7)],
            [(10, 7), (6, 6), (10, 10), (10, 7)],
            [(10, 7), (10, 10), (10, 10), (7, 7)],
            [(10, 7), (10, 10), (10, 6), (10, 7)],
        ]
        raw = replay.canonical({f"P{i}": p for i, p in enumerate(paths)}, times)
        packet = replay.transport.pack(raw)
        self.assertEqual(
            replay.transport.inspect(packet, 10, 40)["check"], ["P1", "P3"]
        )
        self.assertEqual(replay.transport.inspect(packet, 20, 40)["check"], ["P1"])
        self.assertEqual(replay.transport.inspect(packet, 30, 40)["check"], [])
        s = Counter()
        replay.measure(paths, times, s, Counter())
        self.assertEqual(
            (s["same"], s["found0"], s["found1"], s["found2"]), (2, 2, 1, 0)
        )

    def test_full_page_and_upper_limit(self):
        path = [(20, 15), (20, 20), (20, 15)]
        times = [(10, 11), (20, 21), (30, 31)]
        counts = Counter()
        volume = Counter()
        wire = Counter()
        replay.measure([path] * 100, times, counts, volume, wire)
        self.assertEqual(counts["found0"], 100)
        self.assertEqual(volume["batches"], 1)
        self.assertLess(wire["csv"], volume["csv"])
        with self.assertRaises(ValueError):
            replay.measure([path] * 101, times, Counter(), Counter())
