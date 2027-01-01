"""Reconstruct paired outcomes from the received bodies and frame clocks."""

import hashlib
import json
import unittest
from collections import Counter
from copy import deepcopy

from optional import sitemap_evidence as ev


class PointChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = ev.REPORT.read_bytes()
        cls.frozen = hashlib.sha256(raw).hexdigest()
        cls.data = json.loads(raw)

    def test_all_evidence(self):
        self.assertEqual(
            self.frozen,
            "bc1c314b7de9946475eea17eb94aaeab92f2b5f9799a2d9c455833710bcf6225",
        )
        s = ev.verify(self.data)
        self.assertEqual(
            sorted(position // 4 for _, position in ev.PLAN[:25]), list(range(25))
        )
        total = sum((v for case in s.values() for v in case.values()), Counter())
        self.assertEqual(
            [
                total[k]
                for k in (
                    "samples",
                    "requested",
                    "hit",
                    "unknown",
                    "quiet",
                    "miss",
                    "reads",
                    "setup",
                    "carts",
                )
            ],
            [46848, 161, 160, 2, 24, 102, 1152, 144, 195],
        )
        self.assertEqual(
            max(v["max_gap"] for case in s.values() for v in case.values()), 59
        )
        p = s["price"]
        for key, expected in {
            "reads": [100, 100, 125, 125, 125, 125, 50, 50],
            "setup": [0, 0, 25, 25, 25, 25, 0, 0],
            "body": [23900, 70750, 23650, 38259, 61623, 38259, 14200, 23450],
            "hit": [1, 1, 0, 24, 25, 25, 25, 25],
            "unknown": [1, 0, 0, 1, 0, 0, 0, 0],
        }.items():
            self.assertEqual([p[k][key] for k in ev.LANES], expected)
        self.assertEqual(
            [s["delivery"][k]["hit"] for k in ev.LANES], [0, 0, 1, 0, 0, 2, 2, 2]
        )
        self.assertEqual(
            [s["scheduled"][k]["hit"] for k in ev.LANES], [1, 1, 1, 1, 1, 1, 2, 2]
        )
        for name in ("stop", "higher", "fee"):
            self.assertEqual(sum(a["quiet"] for a in s[name].values()), 8)

    def test_corrupt_evidence(self):
        for change in (
            lambda row: row["rounds"][0]["scans"]["map"].update(picks=[1]),
            lambda row: row["rounds"][1]["scans"]["map"]["http"][0].__setitem__(1, 200),
            lambda row: row["rounds"][0]["scans"]["map"]["http"][0].__setitem__(2, 20),
            lambda row: row["rounds"][0]["received"]["map"][0].update(total=80000),
            lambda row: row["rounds"][0].update(done=row["base"] + 2600),
            lambda row: row["receipts"].update(map=[]),
            lambda row: row["screens"]["map"]["score"].update(outcome="unknown"),
            lambda row: row["screens"]["map"]["samples"]["states"][1].__setitem__(
                1, "wrong"
            ),
        ):
            r = deepcopy(self.data["trials"][0])
            change(r)
            with self.assertRaises(RuntimeError):
                ev.score(self.data, r, "map")
        with self.assertRaises(RuntimeError):
            ev.verify(self.data | {"orders": 1})
