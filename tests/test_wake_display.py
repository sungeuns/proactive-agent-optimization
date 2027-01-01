"""Offline checks for the synthetic Dunst screen traces."""

import hashlib
import json
import unittest
from collections import Counter

from optional.wake_display import POLICIES, REPORT, assignments, audit, inspect, timeout
from optional.woo.screen import encode


class WakeDisplayTests(unittest.TestCase):
    def test_balanced(self):
        expected = {(b, p) for b in (120, 230, 325, 500) for p in POLICIES}
        self.assertEqual(len(assignments()), 16)
        for slots in zip(*assignments(), strict=True):
            self.assertEqual(set(slots), expected)

    def test_minimum_and_expiry(self):
        for p in POLICIES:
            self.assertIsNone(timeout(p, 0))
            self.assertEqual(timeout(p, 500), 360)
        self.assertIsNone(timeout("guard", 194))
        self.assertEqual(timeout("guard", 195), 140)
        self.assertIsNone(timeout("full", 414))
        self.assertEqual(timeout("full", 415), 360)

    def test_cutoff_inside_sampling_interval(self):
        for last, state in ((170, "cleared"), (180, "uncertain"), (190, "late")):
            samples = [
                [t, "exact" if 100 <= t <= last else "blank"]
                for t in range(-20, 251, 10)
            ]
            entry = {"budget": 120, "timeout": 120, "screen": encode(samples)}
            self.assertEqual(inspect(entry)["state"], state)
            samples[-3][1] = "unknown"
            entry["screen"] = encode(samples)
            self.assertEqual(inspect(entry)["state"], "invalid")

    def test_frozen_frames(self):
        raw = REPORT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "dc7d27b807fb0ba3a0e93932eb457b0ce7218c60fe54390f9c7ab4c227246356",
        )
        data = json.loads(raw)
        results = audit(data)

        def counts(b, p):
            return Counter(r["state"] for r in results[b, p])

        for b, n in [(120, 2), (230, 3), (325, 1)]:
            self.assertEqual(counts(b, "fixed"), {"late": 8})
            self.assertEqual(counts(b, "cap"), {"late": n, "uncertain": 8 - n})
            self.assertEqual(
                counts(b, "guard"), {"suppressed" if b == 120 else "cleared": 8}
            )
            self.assertEqual(counts(b, "full"), {"suppressed": 8})
        for p in POLICIES:
            self.assertEqual(counts(500, p), {"cleared": 8})
        data[0][0]["timeout"] = -1
        with self.assertRaises(ValueError):
            audit(data)
