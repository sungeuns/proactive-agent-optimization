"""Check restartable watches against the two additional archive samples."""

import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_rhythm_device as replay


class FileReplayTest(unittest.TestCase):
    def test_actual_counts_include_the_quiet_year(self):
        doc = replay.read()
        self.assertEqual(doc["years"]["2018"]["episodes"], 0)
        self.assertEqual(doc["years"]["2020"]["episodes"], 37)
        for k, n in (("mid", 6), ("public", 7)):
            a = doc["years"]["2020"][k]
            self.assertEqual((a["requests"], a["history"], a["within3h"]), (160, 36, n))
            self.assertEqual(a["updates"], a["retries"])
            self.assertGreater(a["resumed"], 0)
        for key in ("history", "within3h", "retries", "suffix_bytes", "requests"):
            altered = deepcopy(doc)
            altered["years"]["2020"]["public"][key] += 1
            with self.assertRaises(ValueError):
                replay.check(altered)

    def test_lookahead_prevention_reentry_and_retained_cursor(self):
        day = replay.DAY
        at = replay.base.START + 4 * replay.WEEK
        when = datetime(2020, 5, 12, tzinfo=replay.clock.KST)
        # Drop at 08:00 during training. Enroll inside, cross twice on the first day.
        station = (
            [
                at - 29 * day,
                at - day + 8 * 3600,
                at + 1,
                at + 8 * 3600,
                at + 9 * 3600,
                at + 12 * 3600,
            ],
            [100, 75, 100, 76, 100, 74],
        )
        plan, _ = replay.advice([station], at, when)
        self.assertEqual(plan["daily_kst"], ["08:30"])
        self.assertEqual(plan["samples"], 1)
        result = {
            "episodes": 0,
            "edits": 0,
            "lines": 0,
            "hours": [0] * 24,
            "samples": 0,
        }
        for key in replay.ARMS:
            result[key] = dict.fromkeys(
                (*replay.app.FIELDS, "within3h", "current3h"), 0
            )
        with TemporaryDirectory() as tmp:
            replay.replay_week([station], "2020", 4, Path(tmp).resolve(), result)
        self.assertEqual(result["episodes"], 2)
        self.assertEqual(result["public"]["history"], 2)
        self.assertEqual(result["mid"]["history"], 1)
        for key in replay.ARMS:
            self.assertEqual(result[key]["current"], 0)
            self.assertEqual(result[key]["within3h"], 1)
