"""Test the desktop-only crossover and its visible-screen decision rules."""

import json
import unittest

from optional import catch_renew_reprice_cold as cold


class ColdDisplayTrial(unittest.TestCase):
    def test_replay_and_denominators(self):
        replay = cold.audit(cold.read())
        self.assertEqual(replay, json.loads(cold.OUT.read_bytes()))
        groups = replay["groups"]
        self.assertEqual(
            groups["first"]["fixed"]["outcomes"], {"absent": 10, "short": 6}
        )
        for trial in ("first", "second"):
            for method in ("fixed", "remaining"):
                cell = groups[trial][method]
                self.assertEqual(cell["n"], 16)
                self.assertEqual([x["n"] for x in cell["delays"].values()], [8, 8])
                if trial == "second" or method == "remaining":
                    self.assertEqual(cell["outcomes"], {"shown": 16})
        self.assertEqual(len({r["device"] for r in replay["rows"]}), 32)

    def test_rejects_confused_assignment(self):
        data = cold.read()
        data["runs"][1]["calls"][3][0] = True
        with self.assertRaises(ValueError):
            cold.audit(data)

    def test_rejects_timeout_off_by_one(self):
        data = cold.read()
        data["runs"][0]["calls"][1][2] += 1
        with self.assertRaises(ValueError):
            cold.audit(data)

    def test_rejects_unrecorded_frame(self):
        data = cold.read()
        data["runs"][0]["frames"].pop()
        with self.assertRaises(ValueError):
            cold.audit(data)

    def test_rejects_screen_before_send(self):
        data = cold.read()
        data["runs"][0]["frames"][0][0][1] = 1
        with self.assertRaises(ValueError):
            cold.audit(data)

    @staticmethod
    def sample():
        return [
            [i * 25 * cold.MS, int(20 <= i <= 60), i * 25 * cold.MS] for i in range(170)
        ]

    @staticmethod
    def status(frames):
        return cold.display(frames, [False, 300 * cold.MS, 1190, 1, 301 * cold.MS])[
            "outcome"
        ]

    def test_minimum_visible_time_is_inclusive(self):
        frames = self.sample()
        self.assertEqual(self.status(frames), "shown")
        frames[60][1] = 0
        self.assertEqual(self.status(frames), "short")

    def test_expiry_is_exclusive(self):
        frames = self.sample()
        for i in range(61, 160):
            frames[i][1] = 1
        self.assertEqual(self.status(frames), "late")

    def test_unknown_frame_invalidates_apparent_success(self):
        frames = self.sample()
        frames[99][1] = "e" * 64
        self.assertEqual(self.status(frames), "unknown")

    def test_sample_gap_is_unknown(self):
        frames = self.sample()
        for i in range(75, 82):
            frames[i][0] = frames[i][2] = 81 * 25 * cold.MS
        self.assertEqual(self.status(frames), "unknown")

    def test_duplicate_is_not_a_success(self):
        frames = self.sample()
        frames[75][1] = 1
        self.assertEqual(self.status(frames), "duplicate")
