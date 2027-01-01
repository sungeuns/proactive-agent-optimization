"""End-to-end and exhaustive checks of the missing-observation comparison."""

import itertools
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_tail_kit as kit
from tools import lantern_latch_pulse_tail_cli as cli


def series(values):
    return [
        (
            "id,price,shipping,availability,observed_at,brand\n"
            f"PRIVATE,{value} KRW,KR:::0 KRW,in_stock,2025-03-10T09:{i:02}:00Z,Shop\n"
        ).encode()
        for i, value in enumerate(values)
    ]


def expected(values, skip, mode):
    """Use the first surviving observation of each run, independently of payloads."""
    stops = range(2, len(values) + 1)
    starts = [i for i in stops if values[i - 2] > 100 >= values[i - 1]]
    detected = exact = optimistic = expired = opened = 0
    for start in starts:
        end = next(
            (i for i in stops if i > start and values[i - 1] > 100), len(values) + 1
        )
        receipt = next((i for i in range(start, end) if i not in skip), None)
        if receipt is not None:
            if mode == "current":
                previous = max(i for i in range(1, receipt) if i not in skip)
                found = values[previous - 1] > 100
                proved = found and previous == receipt - 1
            else:
                depth = (
                    32 if mode == "auto" else 1 if mode == "direct" else int(mode[4:])
                )
                found = proved = receipt - start < depth
            if found:
                detected += 1
                exact += proved
                optimistic += proved or receipt == start
                continue
        if end > len(values):
            opened += 1
        else:
            expired += 1
    return detected, exact, optimistic, expired, opened


class TailCli(unittest.TestCase):
    def bundled(self, folder, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", kit.NAME, *args],
            cwd=folder,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def test_isolated_archive_recreates_example_and_rejects_private_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            payload = kit.build()
            kit.verify(payload)
            file = folder / kit.NAME
            file.write_bytes(payload)
            with zipfile.ZipFile(file) as archive:
                self.assertIsNone(archive.testzip())
                self.assertIn("START.ko.md", archive.namelist())
                for name in archive.namelist():
                    self.assertFalse(
                        ".." in Path(name).parts or Path(name).is_absolute()
                    )
                    if name.startswith("example/"):
                        archive.extract(name, folder)
            samples = sorted((folder / "example").glob("*.csv"))
            limits = folder / "example/budgets.json"
            demo = self.bundled(folder, "demo")
            replay = self.bundled(folder, "compare", "--skip", "2,3", limits, *samples)
            self.assertEqual(demo.returncode, 0, demo.stderr)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertEqual(replay.stdout, demo.stdout)
            self.assertEqual(json.loads(demo.stdout), cli.demo())
            for private in ("BOOK", "TEA", "100000", "day1.csv", tmp):
                self.assertNotIn(private, demo.stdout)
            complete = self.bundled(folder, "compare", limits, *samples)
            self.assertEqual(complete.returncode, 0, complete.stderr)
            self.assertEqual(
                json.loads(complete.stdout)["arms"]["direct"]["detected"], 4
            )
            bad = folder / "PRIVATE.json"
            bad.write_text('{"BOOK":100000,"BOOK":200000}')
            for args in (
                ("--skip", "2,2", limits, *samples),
                ("--skip", "1", limits, *samples),
                ("--skip", "6", limits, *samples),
                ("--skip", "2,", limits, *samples),
                ("--skip", "PRIVATE", limits, *samples),
                (bad, *samples),
                (limits, *reversed(samples)),
                (limits, samples[0]),
            ):
                failed = self.bundled(folder, "compare", *args)
                self.assertEqual(failed.returncode, 2)
                self.assertEqual(failed.stdout, "")
                for private in ("Traceback", "PRIVATE", "BOOK", "100000", tmp):
                    self.assertNotIn(private, failed.stderr)

    def test_loss_and_wiring_costs_include_dropped_packets(self):
        demo = cli.demo()
        self.assertEqual(demo["episodes"], 4)
        self.assertEqual(demo["ended"], 1)
        self.assertEqual(demo["vanished_before_arrival"], 1)
        self.assertFalse(demo["sent"] or demo["may_display"])
        self.assertTrue(demo["synthetic_deadline_for_size_only"])
        for mode, detected, proved, size in zip(
            cli.MODES,
            (2, 1, 2, 3, 3, 3),
            (1, 1, 2, 3, 3, 3),
            (120, 85, 140, 164, 164, 164),
            strict=True,
        ):
            arm = demo["arms"][mode]
            self.assertEqual((arm["detected"], arm["exact_start"]), (detected, proved))
            self.assertEqual(arm["missed_expired"], 1)
            self.assertEqual(arm["missed_open"], 3 - detected)
            self.assertEqual(arm["bytes"], size)
            self.assertEqual(arm["bytes"], arm["payload_bytes"] + 16 * arm["frames"])
            self.assertEqual(arm["with64"], size + 64 * arm["frames"])
            self.assertEqual(arm["dropped_frames"], 2)
        self.assertEqual(demo["arms"]["direct"]["dropped_bytes"], 59)
        self.assertEqual(demo["arms"]["tail4"]["delay_ticks_max"], 2)

    def test_short_histories_and_loss_masks_against_run_intervals(self):
        for values in itertools.product((100, 101), repeat=5):
            rows = series(values)
            for mask in range(16):
                skipped = {i + 2 for i in range(4) if mask & (1 << i)}
                result = cli.compare(rows, {"PRIVATE": 100}, skipped)
                for k, arm in result["arms"].items():
                    scores = tuple(
                        arm[x]
                        for x in (
                            "detected",
                            "exact_start",
                            "optimistic_start",
                            "missed_expired",
                            "missed_open",
                        )
                    )
                    self.assertEqual(
                        scores, expected(values, skipped, k), (values, skipped, k)
                    )
                    self.assertEqual(
                        scores[0] + scores[3] + scores[4], result["episodes"]
                    )

    def test_skip_everything_separates_expired_from_still_open(self):
        result = cli.compare(cli.examples(), cli.EXAMPLE_CAPS, [2, 3, 4, 5])
        self.assertEqual(result["vanished_before_arrival"], 1)
        self.assertEqual(result["open_without_arrival"], 3)
        for arm in result["arms"].values():
            self.assertEqual(arm["detected"], 0)
            self.assertEqual(arm["missed_expired"], 1)
            self.assertEqual(arm["missed_open"], 3)
            self.assertEqual(arm["dropped_bytes"], arm["bytes"])
            self.assertIsNone(arm["delay_ticks_max"])

    def test_32_step_boundary_and_optimistic_guess(self):
        result = cli.compare(
            series([101] + [100] * 32), {"PRIVATE": 100}, list(range(2, 33))
        )
        self.assertEqual(result["arms"]["tail32"]["exact_start"], 1)
        self.assertEqual(result["arms"]["tail32"]["delay_ticks_sum"], 31)
        self.assertEqual(result["arms"]["tail8"]["detected"], 0)
        result = cli.compare(series([101, 101, 100]), {"PRIVATE": 100}, [2])
        current = result["arms"]["current"]
        self.assertEqual(current["optimistic_start"], 1)
        self.assertEqual(current["exact_start"], 0)

    def test_prices_not_private_limits_determine_traffic(self):
        muted = cli.compare(cli.examples(), {"TEA": 1}, [2, 3])
        actual = cli.demo()
        self.assertEqual(muted["episodes"], 0)
        for mode, row in muted["arms"].items():
            for k in ("frames", "bytes", "dropped_bytes", "with64"):
                self.assertEqual(row[k], actual["arms"][mode][k])
        stable = cli.compare(series([100, 100]), {"PRIVATE": 100})
        for mode, row in stable["arms"].items():
            self.assertEqual(row["frames"], int(mode in ("current", "auto")))

    def test_tsv_and_validation(self):
        first, second = series([101, 100])
        caps = {"PRIVATE": 100}
        rows = [first, second]
        tsv = [r.replace(b",", b"\t") for r in rows]
        self.assertEqual(cli.compare(rows, caps), cli.compare(tsv, caps))
        for skip in ([0], [1], [True], [2, 2], [3], "2"):
            with self.assertRaises(ValueError):
                cli.compare(rows, caps, skip)
        for data in (
            [first],
            [second, first],
            [first, second.replace(b"Shop", b"Other")],
            [first, second.replace(b"PRIVATE", b"Other")],
            series([101] * 34),
        ):
            with self.assertRaises(ValueError):
                cli.compare(data, caps)
        for invalid in ({}, {"X": 1}, {"PRIVATE": True}):
            with self.assertRaises(ValueError):
                cli.compare(rows, invalid)
        with (
            patch.object(cli.pace, "MAX_BYTES", len(first) + len(second) - 1),
            self.assertRaises(ValueError),
        ):
            cli.compare(rows, caps)
