"""Verify source continuity, retries, eligibility and both packaged demos."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import lantern_flash_fast as fast
from optional import lantern_flash_kit as kit
from optional import lantern_flash_loss as loss
from optional import lantern_flash_start as start
from optional import lantern_flash_trial as trial
from tools import lantern_flash as device
from tools import lantern_flash_publish as pub
from tools import lantern_flash_watch as watch


class Flash(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)
        self.path = self.folder / "a.db"
        self.rows = trial.load(False)["rows"]

    def state(self, n):
        row = self.rows[n - 1]
        return row["full"][1][0], row["notice"][2]

    def publish(self, n):
        obj, at = self.state(n)
        with patch.object(device, "now", return_value=at):
            return pub.ingest(self.folder, obj)

    def test_publisher_rejects_gap_and_altered_noop(self):
        self.assertIsNone(self.publish(1))
        with self.assertRaises(ValueError):
            self.publish(3)
        expected = self.publish(2)
        self.assertIsNone(self.publish(2))
        obj, stamp = self.state(2)
        with patch.object(device, "now", return_value=stamp):
            self.assertEqual(pub.repeat(self.folder, expected), expected)
            obj["at"] -= 1
            with self.assertRaises(ValueError):
                pub.ingest(self.folder, obj)
        with patch.object(device, "now", return_value=expected["expires"]):
            self.assertIsNone(pub.latest(self.folder, True))
        self.publish(3)
        self.assertIsNone(pub.repeat(self.folder, expected))

    def test_receipt_and_wrong_zone(self):
        self.publish(1)
        for k in ("zone", "total"):
            packet, stamp = self.state(2)
            proof = packet["receipts"][0]
            if k == "zone":
                proof["zone"] = 2
            else:
                proof["cart"]["totals"]["total_price"] = "1"
            with (
                self.assertRaises(ValueError),
                patch.object(device, "now", return_value=stamp),
            ):
                pub.ingest(self.folder, packet)
            proof["zone"] = 4
        self.assertEqual(pub.latest(self.folder)["seq"], 1)

    def test_watcher_skips_foreign_and_duplicate(self):
        self.publish(1)
        with patch.object(device, "now", return_value=self.state(1)[1]):
            device.handle(
                self.path,
                "demo",
                "init",
                pub.latest(self.folder) | {"watches": trial.run.roster()},
            )
        self.publish(2)
        msg = self.publish(3)
        with patch.object(device, "now", return_value=msg["expires"] - 1):
            self.assertIsNone(
                watch.consume(self.folder, self.path, "demo", msg | {"unit": 12})
            )
            result = watch.consume(self.folder, self.path, "demo", msg)
            self.assertEqual(len(result["ready"]), 3)
            self.assertIsNone(watch.consume(self.folder, self.path, "demo", msg))
            self.assertEqual(watch.pending(self.folder, self.path, "demo"), result)
        self.publish(4)
        with patch.object(device, "now", return_value=self.state(4)[1]):
            self.assertIsNone(watch.pending(self.folder, self.path, "demo"))

    def test_stream_framing_and_release(self):
        from tools import lantern_flash_stream as stream

        body = pub.head(self.state(1)[0]) | {"watches": trial.run.roster()}
        with patch.object(device, "now", return_value=self.state(1)[1]):
            stream.serve(
                self.path,
                "demo",
                io.BytesIO(device.encode(["init", body]) + b"\n"),
                io.BytesIO(),
            )
        for payload in (b"{}\n", b'["accept",{}]', b'["anything",{}]\n', b"x" * 140000):
            with self.assertRaises(ValueError):
                stream.serve(self.path, "demo", io.BytesIO(payload), io.BytesIO())
        with patch.object(device, "now", return_value=self.state(2)[1]):
            out = io.BytesIO()
            inp = b"".join(
                device.encode(pair) + b"\n"
                for pair in [
                    ["accept", self.rows[1]["notice"][1]],
                    ["pending", pub.head(self.state(2)[0])],
                    ["withdraw", {"slot": "s03b04"}],
                    ["pending", pub.head(self.state(2)[0])],
                ]
            )
            stream.serve(self.path, "demo", io.BytesIO(inp), out)
            results = list(map(json.loads, out.getvalue().splitlines()))
            self.assertEqual([len(results[i]["ready"]) for i in (1, 3)], [2, 1])

    def test_relay_never_retries_across_intervening_rise(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        for seq in (1, 2, 3):
            self.publish(seq)
        iterator = pub.relay(self.folder, read, 5)
        for n in (4, 5, 6):
            packet, t = self.state(n)
            os.write(write, device.encode(packet) + b"\n")
            if n != 5:
                with patch.object(device, "now", return_value=t):
                    self.assertEqual(next(iterator)["seq"], n)
        with patch.object(device, "now", return_value=self.state(6)[1]):
            self.assertEqual(next(iterator)["seq"], 6)
        iterator.close()

    def test_trial_controls(self):
        for again, want in ((False, 212), (True, 250)):
            doc = trial.load(again)
            stats = trial.verify(doc, again)
            self.assertEqual(stats["counts"]["ready"], want)
            self.assertEqual(stats["counts"]["screens"], 15 if again else 11)
            doc["rows"][2]["host"][1]["ready"][0]["sample_krw"] += 1
            with self.assertRaises(ValueError):
                trial.verify(doc, again)
        altered = fast.load()
        altered["record"]["rows"][1]["repeat"][1]["expires"] += 1
        with self.assertRaises(ValueError):
            fast.score(altered)
        data = start.read()
        self.assertEqual(len(start.compare(data)["shared"]), 4)
        data["rounds"][0]["log"][3][2]["ready"] = []
        with self.assertRaises(ValueError):
            start.compare(data)

    def test_loss_math(self):
        result = loss.study()
        self.assertEqual(sum(x["patterns"] for x in result["losses"]), 16384)
        self.assertEqual(result["pair_min_max"][4], [112, 241])
        self.assertEqual(result["fixed"]["current"], 90)
        self.assertEqual(result["fixed"]["wrong"], 4)
        self.assertEqual(result["fixed"]["reset"], 175)
        self.assertEqual(sum(c[0] for c in result["caps"].values()), 212)
        for n, counts in enumerate(result["losses"]):
            self.assertEqual(counts["pair"] * 14, counts["patterns"] * 250 * (14 - n))

    def test_portable_demo(self):
        web, raw = kit.build()
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(raw)) as z,
        ):
            z.extractall(tmp)
            root = Path(tmp) / kit.NAME
            self.assertEqual((root / "docs/lantern-flash.ko.html").read_bytes(), web)
            self.assertNotIn(b'"watches"', (root / "example.json").read_bytes())
            for args, count in [([], 6), (["63122", "100000", "--miss"], 9)]:
                p = subprocess.run(
                    [sys.executable, "-I", "-B", "tools/lantern_flash_demo.py", *args],
                    cwd=root,
                    capture_output=True,
                    check=True,
                    timeout=8,
                )
                self.assertEqual(len(json.loads(p.stdout)["matches"]), count)
