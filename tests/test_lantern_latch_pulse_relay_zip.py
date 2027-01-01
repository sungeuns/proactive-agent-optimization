"""Exercise the private, one-based slot relay as separate isolated ZIP processes."""

import json
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

from optional import lantern_latch_pulse_kit as kit
from tests import test_lantern_latch_pulse_watch as fixtures

SOURCE = ("source.db", "Cafe")
DEVICES = ("first.db", "second.db", "third.db")
LISTEN = ("relay", "listen", *SOURCE)
PUBLISH = ("wake", "publish", *SOURCE)


class RelayZip(unittest.TestCase):
    sheet = fixtures.WatchZip.sheet
    invoke = fixtures.WatchZip.invoke
    watch = fixtures.WatchZip.watch
    finished = fixtures.WatchZip.finished

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="relay 실습 ")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        archive = self.folder / "OfferWatch-Changes.zip"
        archive.write_bytes(kit.build())
        self.command = (sys.executable, "-I", "-B", archive.name)
        self.epoch = int(time.time()) - 20
        self.assertEqual(self.invoke(*PUBLISH, raw=self.sheet(0)), b"")
        caps = ({"COFFEE": 100000}, {"COFFEE": 99000}, {"BOOK": 100000})
        for device, limits in zip(DEVICES, caps, strict=True):
            (self.folder / "caps.json").write_text(json.dumps(limits))
            result = self.watch("start", device, *SOURCE, "caps.json")
            self.assertEqual((result["status"], result["through"]), ("enrolled", 1))
            self.assertEqual(result["pending"], {})

    @contextmanager
    def listen(self, devices=DEVICES, seconds=6):
        with subprocess.Popen(
            [
                *self.command,
                *LISTEN,
                *devices,
                "--seconds",
                str(seconds),
                "--timers",
                "1",
                "--retry",
                "1",
            ],
            cwd=self.folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as process:
            try:
                self.event(process, "startup", 1, [])
                yield process
            finally:
                if process.poll() is None:
                    process.kill()

    def event(self, process, reason, seq, slots):
        # Read one flushed line with a deadline. Extra output from a delayed
        # task must never be mistaken for the next expected event.
        deadline = time.monotonic() + 8
        raw = bytearray()
        while not raw.endswith(b"\n"):
            ready, _, _ = select.select(
                [process.stdout], [], [], max(0, deadline - time.monotonic())
            )
            self.assertTrue(ready, f"Timed out waiting for {reason}")
            chunk = os.read(process.stdout.fileno(), 4096)
            self.assertTrue(chunk, f"Relay closed before {reason}")
            raw.extend(chunk)
        expected = {
            "reason": reason,
            "slots": slots,
            "through": seq,
            "may_display": False,
        }
        # Exact keys/types and compact framing. Never forward paths, SKUs,
        # budgets, private candidates, or an authority to display.
        line = json.loads(raw)
        self.assertEqual(raw, json.dumps(line, separators=(",", ":")).encode() + b"\n")
        self.assertEqual(
            json.dumps(line, sort_keys=True), json.dumps(expected, sort_keys=True)
        )

    def receipt(self, device, seq):
        result = self.watch("resume", device, *SOURCE)
        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["through"], seq)
        self.assertIs(result["may_display"], False)
        self.assertEqual(
            result["pending"],
            {"COFFEE": {"origin": seq, "through": seq, "total": 99000}},
        )

    def test_retry_only_unread_device_then_quiet_timer_after_pipe_eof(self):
        first, second, _ = DEVICES
        start = time.monotonic()
        with self.listen() as process:
            sent = time.monotonic()
            # Connect the two children directly. Lowering just the shipping
            # cost crosses both caps, including equality for slot two.
            self.invoke(*PUBLISH, raw=self.sheet(1, fee=2000), output=process.stdin)
            self.event(process, "signal", 2, [1, 2])
            process.stdin.close()
            self.receipt(first, 2)
            self.event(process, "retry", 2, [2])
            self.assertGreaterEqual(time.monotonic() - sent, 0.9)
            self.receipt(second, 2)
            self.event(process, "timer", 2, [])
            self.assertGreaterEqual(time.monotonic() - start, 5.8)
            self.finished(process)
        # Reading is a receipt, not a purchase, screen handoff or deletion.
        again = self.watch("resume", first, *SOURCE)
        self.assertEqual(again["status"], "unchanged")
        self.assertEqual(again["pending"]["COFFEE"]["origin"], 2)

    def test_changed_fee_split_unrelated_drop_and_coalesced_reentry(self):
        first, second, book = DEVICES
        with self.listen((book, first, second), seconds=5) as process:

            def publish(t, fee, other=107000):
                return self.invoke(
                    *PUBLISH, raw=self.sheet(t, unit=95000, fee=fee, book=other)
                )

            self.assertEqual(publish(1, 6000, 108000), b"")  # Same delivered price.
            process.stdin.write(b"!")
            self.event(process, "signal", 2, [])
            hint = publish(2, 6000)  # Only BOOK falls and remains over budget.
            self.assertEqual(hint, b"!")
            process.stdin.write(hint)
            self.event(process, "signal", 3, [])
            hint = publish(3, 4000)
            self.assertEqual(hint, b"!")
            process.stdin.write(hint)
            self.event(process, "signal", 4, [2, 3])
            self.receipt(first, 4)
            self.assertEqual(self.watch("withdraw", second)["status"], "withdrawn")
            # A rise and a new entry at exactly the previous price. Only a
            # single burst arrives and the withdrawn slot must stay quiet.
            self.assertEqual(publish(4, 6000), b"")
            hint = publish(5, 4000)
            self.assertEqual(hint, b"!")
            process.stdin.write(hint * 32)
            self.event(process, "signal", 6, [2])
            self.receipt(first, 6)
            process.stdin.close()
            self.event(process, "timer", 6, [])
            self.finished(process)

    def test_duplicate_devices_and_malformed_hint_fail_closed(self):
        first, _, _ = DEVICES
        self.invoke(
            *LISTEN,
            first,
            first,
            "--seconds",
            "6",
            "--timers",
            "1",
            "--retry",
            "1",
            ok=False,
        )
        with self.listen() as process:
            self.assertEqual(self.invoke(*PUBLISH, raw=self.sheet(1, fee=2000)), b"!")
            process.stdin.write(b"!x")
            self.finished(process, ok=False)
        self.receipt(first, 2)

    def test_quiet_collect_commits_locally_without_exposing_watch_details(self):
        collect = ("relay", "collect", *SOURCE, *DEVICES)
        self.assertEqual(self.invoke(*PUBLISH, raw=self.sheet(1, fee=2000)), b"!")
        self.assertEqual(self.invoke(*collect, "--quiet"), b"")
        for device in DEVICES[:2]:
            result = self.watch("resume", device, *SOURCE)
            self.assertEqual(result["status"], "unchanged")
            self.assertIs(result["may_display"], False)
            self.assertEqual(
                result["pending"],
                {"COFFEE": {"origin": 2, "through": 2, "total": 99000}},
            )
        summary = {"updated": 0, "sent": False, "may_display": False}
        self.assertEqual(json.loads(self.invoke(*collect)), summary)
        self.assertEqual(
            self.invoke(*PUBLISH, raw=self.sheet(2, fee=2000, book=99000)), b"!"
        )
        self.assertEqual(json.loads(self.invoke(*collect)), summary | {"updated": 1})
        self.assertEqual(json.loads(self.invoke(*collect)), summary)
        self.invoke(*collect, "--quiet", "--age", "1", ok=False)

    def test_relay_demo_in_the_downloaded_archive(self):
        self.assertEqual(
            json.loads(self.invoke("relay", "demo")),
            {
                "other_drop": [],
                "first": [1, 2],
                "lost": [2],
                "retry_after_5s": [2],
                "received": 2,
                "after_withdrawal": [],
                "sent": False,
                "may_display": False,
            },
        )
