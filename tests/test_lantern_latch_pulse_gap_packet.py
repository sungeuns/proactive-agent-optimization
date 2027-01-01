"""Public batches must work without access to an individual watch."""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import lantern_latch_pulse_gap_kit as kit
from optional import lantern_latch_pulse_gap_packet as pk
from tests.test_lantern_latch_pulse_gap_compare import CAPS, A, B, C, inputs
from tools import lantern_latch_pulse_gap_compare as cli


def frame(t, sku=0):
    return (
        sku.to_bytes(2, "big")
        + t.to_bytes(4, "big")
        + (119).to_bytes(5, "big")
        + (95).to_bytes(5, "big")
    )


class PacketTest(unittest.TestCase):
    def test_earliest_timer_wins_and_inclusive_deadline(self):
        frames = [
            frame(1, 1),
            frame(3600),
            frame(3601),
            frame(3602, 1),
            frame(pk.ref.WEEK),
        ]
        groups = list(pk.pack(frames, 60))
        self.assertEqual([t for t, _ in groups], [3601, 7202, pk.ref.WEEK])
        self.assertEqual(b"".join(raw for _, raw in groups), b"".join(frames))
        self.assertEqual(
            list(pk.read_bundles(frames, 60, [100, 50])),
            [(3601, 48, True), (7202, 16, False), (pk.ref.WEEK, 16, True)],
        )
        with self.assertRaises(ValueError):
            list(pk.read_bundles([frame(1), frame(2, 2)], 60, [100]))
        with self.assertRaises(ValueError):
            list(pk.pack([frame(5), frame(4)], 0))

    def test_every_catalog_drop_can_open_a_window(self):
        files = inputs(
            [(1, C, 99), (3600, A, 99), (3601, B, 99), (3602, A, 110), (3602, B, 110)]
        )
        result = cli.compare(*files, CAPS)
        self.assertEqual((result["signals"], result["seller_batches"]), (3, 1))
        self.assertEqual(
            result["arms"]["packet"],
            {"requests": 2, "within3h": 2, "late": 0, "missed": 0},
        )
        self.assertEqual(
            cli.compare(*files, CAPS, delay=1)["arms"]["packet"]["missed"], 2
        )
        self.assertEqual(cli.compare(*files, {C: 100})["seller_batches"], 1)
        self.assertEqual(
            cli.compare(*files, CAPS, wait=3600)["arms"]["weekly"]["missed"], 2
        )
        for field in ("wait", "bundle"):
            for value in (True, -1, 86401, 0.1):
                with self.assertRaises(ValueError):
                    cli.compare(*files, CAPS, **{field: value})

    def test_weekly_cap_and_clock_ties(self):
        signals = [
            item
            for t in range(1, 40, 2)
            for item in ((t, A, 99), (t, B, 99), (t + 1, A, 119), (t + 1, B, 119))
        ]
        result = cli.compare(*inputs(signals), CAPS, bundle=0)
        self.assertEqual(result["seller_batches"], 20)
        self.assertEqual(result["arms"]["packet"], result["arms"]["weekly"])
        self.assertEqual(
            result["arms"]["weekly"],
            {"requests": 15, "within3h": 28, "missed": 12, "late": 0},
        )
        self.assertEqual(
            cli._weekly([100, 110, 111, pk.ref.WEEK], 0, 10), [110, 121, pk.ref.WEEK]
        )

    def test_pinned_comparison_preserves_paired_identity_and_cost(self):
        doc = pk.read()
        for years, totals in (
            (pk.ref.MAIN, (199007, 33748, 22325)),
            (pk.ref.EXTRA, (23795, 4753, 2677)),
        ):
            t = pk.totals(doc, years)
            h, r = t["hours_1"], t["w60_d0"]
            self.assertEqual(
                tuple(r[k] for k in ("sent", "requests", "both_within3h")), totals
            )
            self.assertLess(10 * (r["sent"] + r["requests"]), h["requests"])
            self.assertGreater(r["both_within3h"] * 100, 95 * h["within3h"])
            self.assertLess(t["w60_d0_lost"]["both_within3h"] * 100, 95 * h["within3h"])
        for key in ("frames", "bytes", "received", "sent"):
            bad = deepcopy(doc)
            bad["panels"]["2019"]["w60_d0"][key] += 1
            with self.assertRaises(ValueError):
                pk.check(bad)

    def test_standalone_trial_files_and_no_implicit_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / kit.NAME
            path.write_bytes(kit.build())
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    if name.startswith("trial/"):
                        z.extract(name, root)

            def run(*args):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", str(path), *args],
                    capture_output=True,
                    check=False,
                    cwd=root,
                    timeout=10,
                )

            demo = run("compare-demo")
            files = run(
                "compare",
                "20",
                "trial/opening.csv",
                "trial/changes.csv",
                "trial/closing.csv",
                "trial/budgets.json",
            )
            self.assertEqual(demo.stdout, files.stdout)
            result = json.loads(demo.stdout)
            self.assertEqual(result["arms"]["packet"]["within3h"], 2)
            self.assertEqual(result["arms"]["weekly"]["within3h"], 5)
            self.assertEqual(
                json.loads(run("compare-demo", "--bundle", "0").stdout)["arms"][
                    "packet"
                ]["within3h"],
                5,
            )
            self.assertFalse(
                result["scheduled"] or result["may_display"] or result["sent"]
            )
            for arg in ("--wait", "--delay", "--bundle"):
                error = run("compare-demo", arg, "86401")
                self.assertEqual((error.returncode, error.stdout), (2, b""))
            self.assertEqual(set(root.iterdir()), {path, root / "trial"})
