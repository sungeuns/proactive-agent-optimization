"""Verify rolling 35-day files, CLI contract, and fixed first-catalog controls."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_allowance_device as replay


def paths():
    # The price changes exactly on all three boundaries. The rolling opening
    # price differs from the enrollment basis, which must not change the cap.
    start = replay.base.START
    split = start + 4 * replay.WEEK
    stop = split + replay.WEEK
    return [
        (
            [
                replay.base.ENROLL,
                start,
                split,
                split + 1,
                split + 5,
                split + 9,
                stop,
                stop + 1,
            ],
            [180, 200, 150, 180, 160, 170, 158, 210],
        )
    ]


class DeviceFiles(unittest.TestCase):
    def test_original_budget_three_midnights_and_end_before_delayed_checks(self):
        n, opening, raw, closing, caps = replay.inputs(paths(), "2020", 4)
        self.assertEqual(caps, {"P00": 160})
        self.assertIn(
            b"P00,200 KRW,KR:::0 KRW,in_stock,2020-04-14T00:00:00+09:00", opening
        )
        self.assertIn(
            b"P00,158 KRW,KR:::0 KRW,in_stock,2020-05-19T00:00:00+09:00", closing
        )
        self.assertEqual(n, 5)
        self.assertEqual(
            raw.splitlines()[1], b"1,2020-05-12T00:00:00+09:00,P00,200 KRW,150 KRW"
        )
        self.assertEqual(
            raw.splitlines()[-1], b"5,2020-05-19T00:00:00+09:00,P00,170 KRW,158 KRW"
        )
        hour, episodes, signals, modes = replay.replay_week(paths(), "2020", 4)
        self.assertEqual((hour, episodes, signals), (0, 2, 2))
        self.assertEqual(modes["now"]["weekly"]["within3h"], 2)
        for mode in ("m10", "h1", "h6"):
            self.assertEqual(
                modes[mode]["weekly"],
                {"requests": 2, "within3h": 1, "late": 0, "missed": 1},
            )

    def test_actual_cli_from_local_csv_and_limits_files(self):
        count, opening, raw, closing, caps = replay.inputs(paths(), "2020", 4)
        _, _, _, expected = replay.replay_week(paths(), "2020", 4)
        with TemporaryDirectory() as tmp:
            files = [
                Path(tmp) / name
                for name in ("begin.csv", "edits.csv", "end.csv", "budgets.json")
            ]
            payloads = [opening, raw, closing, json.dumps(caps).encode()]
            for file, body in zip(files, payloads, strict=True):
                file.write_bytes(body)
            for mode, delay in replay.MODES.items():
                run = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-S",
                        "-m",
                        "tools.lantern_latch_pulse_gap_cli",
                        "compare",
                        str(count),
                        *files,
                        "--delay",
                        str(delay),
                        "--wait",
                        "0",
                    ],
                    cwd=replay.data.source.ROOT,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stderr, b"")
                response = json.loads(run.stdout)
                self.assertNotIn(b"P00", run.stdout)
                self.assertTrue(
                    all(
                        response[k] is False
                        for k in ("sent", "scheduled", "may_display")
                    )
                )
                self.assertEqual(
                    {k: response["arms"][k] for k in replay.ARMS}, expected[mode]
                )
            self.assertEqual(set(Path(tmp).iterdir()), set(files))
            self.assertEqual([f.read_bytes() for f in files], payloads)

    def test_coincident_signals_and_weekly_cap_during_a_busy_day(self):
        opening = replay.base.START + 4 * replay.WEEK
        stations = [
            ([replay.base.ENROLL, opening + i], [200, 180]) for i in range(1, 17)
        ]
        stations.extend([stations[0], stations[0]])
        _, episodes, signals, rows = replay.replay_week(stations, "2018", 4)
        self.assertEqual((episodes, signals), (18, 18))
        weekly = rows["now"]["weekly"]
        self.assertEqual(
            weekly, {"requests": 15, "within3h": 16, "late": 2, "missed": 0}
        )
        self.assertEqual(rows["m10"]["weekly"]["within3h"], 18)
        self.assertEqual(rows["now"]["reserve"]["within3h"], 10)
        self.assertEqual(rows["now"]["trigger"]["within3h"], 3)

    def test_weekly_mismatch_is_detected_before_aggregation_for_all_delays(self):
        original = replay.trial.compare
        for delay in replay.MODES.values():

            def changed(*args, selected=delay, **kwargs):
                reply = original(*args, **kwargs)
                if kwargs["delay"] == selected:
                    reply["arms"]["weekly"]["requests"] += 1
                return reply

            with (
                patch.object(replay.trial, "compare", changed),
                self.assertRaises(ValueError),
            ):
                replay.replay_week(paths(), "2018", 4)


class DeviceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.read()

    def test_quiet_period_is_counted_and_delays_are_not_pooled(self):
        silent = replay.totals(self.doc, selected=("2018",))
        self.assertEqual(
            (silent["weeks"], silent["episodes"], silent["signals"]), (20, 0, 241)
        )
        self.assertEqual(silent["arms"]["weekly"]["requests"], 20)
        for mode, daily, reserve, weekly in (
            ("now", 22, 35, (77, 37, 0, 0)),
            ("m10", 23, 34, (77, 37, 0, 0)),
            ("h1", 23, 34, (77, 37, 0, 0)),
            ("h6", 6, 8, (76, 7, 29, 1)),
        ):
            result = replay.totals(self.doc, mode)
            self.assertEqual(
                (result["weeks"], result["episodes"], result["signals"]), (40, 37, 469)
            )
            a = result["arms"]
            self.assertEqual(a["fixed"]["within3h"], 14)
            self.assertEqual(a["public"]["within3h"], 7)
            self.assertEqual(
                a["hourly"], {"requests": 6760, "within3h": 37, "late": 0, "missed": 0}
            )
            for name, q, n in (("trigger", 320, daily), ("reserve", 333, reserve)):
                self.assertEqual((a[name]["requests"], a[name]["within3h"]), (q, n))
            self.assertEqual(tuple(a["weekly"][k] for k in replay.FIELDS), weekly)
        with self.assertRaises(ValueError):
            replay.totals(self.doc, selected=("2018", "2018"))

    def test_reject_aggregates_that_disagree_with_reference_or_budget(self):
        for path in (
            ("weeks",),
            ("signals",),
            ("hours", 0),
            ("modes", "h1", "weekly", "requests"),
            ("modes", "h6", "reserve", "requests"),
            ("modes", "now", "fixed", "within3h"),
            ("modes", "m10", "public", "late"),
        ):
            bad = deepcopy(self.doc)
            row = bad["years"]["2020"]
            for key in path[:-1]:
                row = row[key]
            row[path[-1]] += 1
            with self.subTest(path=path), self.assertRaises(ValueError):
                replay.check(bad)
