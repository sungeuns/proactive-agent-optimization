"""Audit the real wake-up timeline, fault observations and delivered ZIP."""

import io
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_tap_kit as kit
from optional import lantern_tap_pipe as pipe
from optional import lantern_tap_trial as trial
from tools import lantern_tap as tap
from tools import lantern_tap_demo as demo


class TapDelivery(unittest.TestCase):
    def test_measurement(self):
        rows = trial.verify(trial.load())
        self.assertEqual(
            [sum(row[k] for row in rows) for k in ("live", "drop")], [7, 10]
        )
        result = trial.report(rows)
        for field, values in (
            ("read", [19, 11, 11, 11, 11]),
            ("cart", [7, 1, 2, 7, 10]),
            ("shown", [7, 1, 2, 7, 7]),
            ("duplicate", [0, 0, 0, 0, 3]),
            ("bytes", [8187, 4745, 4745, 1320, 4745]),
        ):
            self.assertEqual([m[field] for m in result.values()], values)
        self.assertEqual(sum(r["status"] == "same" for r in rows), 2)
        self.assertEqual(rows[-1]["cause"], "timer")
        self.assertEqual(rows[-1]["total"], 114000)

    def test_reject_tampering(self):
        for kind in (
            "body",
            "claim",
            "agent",
            "wake",
            "deadline",
            "sample",
            "timer",
            "orders",
            "restart",
            "duplicate",
            "gap",
            "cart",
        ):
            d = trial.load()
            r = d["rows"][1]
            pair = r["actions"]["pair"]
            retry = d["resumption"]
            if kind == "body":
                r["event"]["notice"]["prev"] += 1
            if kind == "claim":
                pair["claim"][1]["sku"] = "LOC02"
            if kind == "agent":
                r["event"]["agent"][1]["check"] = False
            if kind == "wake":
                r["event"]["cause"] = "timer"
            if kind == "deadline":
                r["close"] += 100
            if kind == "sample":
                pair["screen"][1][3][1] = "wrong"
            if kind == "timer":
                d["rows"][-1]["event"]["start"] -= 5000
            if kind == "orders":
                d["orders"]["count"] = 1
            if kind == "restart":
                retry["resume"]["notice"]["expires"] += 1
            if kind == "duplicate":
                retry["repeated"][1]["check"] = True
            if kind == "gap":
                retry["gap"]["status"] = "idle"
            if kind == "cart":
                r["truth"][1]["after"]["id"] = 11
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                trial.verify(d)

    def test_old_candidate_stays_closed(self):
        r = trial.load()["rows"][1]["event"]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            first = trial.load()["rows"][0]["event"]
            tap.record(folder, first["read"], first["end"] // 1000)
            t = r["end"] // 1000
            event = tap.record(folder, r["read"], t)
            self.assertEqual(tap.recover(folder, r["read"], t), event)
            tap.record(folder, r["read"] | {"rev": 3, "fee": 7000}, t + 1)
            self.assertIsNone(tap.recover(folder, r["read"], t + 2))
            with self.assertRaises(ValueError):
                tap.record(
                    folder, r["read"] | {"rev": 4, "fee": 4000, "due": t + 4}, t + 3
                )
            with self.assertRaises(ValueError):
                tap.record(folder, r["read"] | {"rev": 5, "fee": 6000}, t + 5)

    def test_replays_all_intervals(self):
        records = json.loads(kit.samples()["sample.json"])
        totals = [r["total"] for r in trial.verify(trial.load())]
        for budget in {v + x for v in set(totals) for x in (-1, 0, 1)}:
            result = demo.replay(records, budget)
            self.assertEqual(
                result["cart_checks"],
                sum(y <= budget < x for x, y in itertools.pairwise(totals)),
            )
        self.assertEqual(len(pipe.verify()), 6)

    def test_zip(self):
        payload, web, raw = kit.build()
        self.assertEqual(payload, kit.DATA.read_bytes())
        self.assertIn(b"script-src 'sha256-", web)
        self.assertNotIn(b"<script defer", web)
        with (
            tempfile.TemporaryDirectory() as folder,
            zipfile.ZipFile(io.BytesIO(raw)) as archive,
        ):
            self.assertIsNone(archive.testzip())
            archive.extractall(folder)
            root = Path(folder) / kit.NAME
            self.assertEqual((root / "docs/lantern-tap.ko.html").read_bytes(), web)
            self.assertEqual(
                (root / kit.plugin.ZIP.name).read_bytes(), kit.plugin.package()
            )
            for cap, count in [(100000, 7), (100001, 6)]:
                result = subprocess.check_output(
                    [sys.executable, "-I", "-B", "tools/lantern_tap_demo.py", str(cap)],
                    cwd=root,
                )
                record = json.loads(result)
                self.assertEqual(record["decreases"], 10)
                self.assertEqual(record["cart_checks"], count)
