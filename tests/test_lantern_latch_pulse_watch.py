"""Exercise the shipped watch and wake commands with real processes and a pipe."""

import json
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from optional import lantern_latch_pulse_kit as kit

SOURCE = ("source.db", "Cafe")
DEVICE = ("watch.db", *SOURCE)
PUBLISH = ("wake", "publish", *SOURCE)
LISTEN = ("wake", "listen", *DEVICE)


class WatchZip(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        archive = self.folder / kit.BUNDLE.name
        archive.write_bytes(kit.build())
        self.command = (sys.executable, "-I", "-B", archive.name)
        (self.folder / "caps.json").write_text('{"COFFEE":100000}')
        self.epoch = int(time.time()) - 20

    def sheet(self, offset, unit=97000, fee=4000, book=108000):
        when = datetime.fromtimestamp(self.epoch + offset, UTC).isoformat()
        return (
            "id,price,shipping,availability,observed_at\n"
            f"COFFEE,{unit} KRW,KR:::{fee} KRW,in_stock,{when}\n"
            f"BOOK,{book} KRW,KR:::0 KRW,in_stock,{when}\n"
        ).encode()

    def invoke(self, *args, raw=b"", ok=True, output=subprocess.PIPE):
        result = subprocess.run(
            [*self.command, *args],
            cwd=self.folder,
            input=raw,
            stdout=output,
            stderr=subprocess.PIPE,
            timeout=8,
            check=False,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr[:500])
            self.assertFalse(result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"Traceback", result.stderr)
            self.assertFalse(result.stdout)
        return result.stdout

    def watch(self, *args, raw=b""):
        return json.loads(self.invoke("watch", *args, raw=raw))

    def enroll(self):
        created = self.watch("capture", *SOURCE, raw=self.sheet(0))
        self.assertEqual((created["status"], created["through"]), ("created", 1))
        first = self.watch("start", *DEVICE, "caps.json")
        self.assertEqual(first["status"], "enrolled")
        self.assertEqual(first["pending"], {})
        self.assertFalse(first["may_display"])

    @contextmanager
    def listener(self, checks, seconds):
        with subprocess.Popen(
            [
                *self.command,
                *LISTEN,
                "--checks",
                str(checks),
                "--seconds",
                str(seconds),
            ],
            cwd=self.folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as process:
            try:
                yield process
            finally:
                if process.poll() is None:
                    process.kill()

    def event(self, process, reason):
        # Read a complete flushed line without an unbounded blocking readline.
        deadline = time.monotonic() + 7
        line = bytearray()
        while not line.endswith(b"\n"):
            ready, _, _ = select.select(
                [process.stdout], [], [], max(0, deadline - time.monotonic())
            )
            self.assertTrue(ready, f"Timed out awaiting {reason}")
            chunk = os.read(process.stdout.fileno(), 4096)
            self.assertTrue(chunk, f"Closed before {reason}")
            line.extend(chunk)
        self.assertEqual(line.count(b"\n"), 1)
        data = json.loads(line)
        self.assertEqual(set(data), {"reason", "result"})
        self.assertEqual(data["reason"], reason)
        self.assertFalse(data["result"]["may_display"])
        return data["result"]

    def finished(self, process, ok=True):
        status = process.wait(timeout=5)
        self.assertFalse(process.stdout.read())
        err = process.stderr.read()
        if ok:
            self.assertEqual(status, 0, err[:500])
            self.assertFalse(err)
        else:
            self.assertNotEqual(status, 0)
            self.assertNotIn(b"Traceback", err)

    def test_demo_crosses_the_catalog_window(self):
        demo = self.watch("demo")
        self.assertEqual(demo["changes_after_enrollment"], 42)
        self.assertTrue(demo["catalog_window_exceeded"])
        self.assertFalse(demo["sent"] or demo["may_display"])
        self.assertEqual(demo["unknown"], [])
        self.assertEqual(
            demo["pending"],
            {
                "COFFEE": {"origin": 3, "through": 43, "total": 99000},
                "BOOK": {"origin": 42, "through": 43, "total": 98000},
            },
        )
        self.assertEqual(
            demo["wider_budget_pending"], {"BOOK": demo["pending"]["BOOK"]}
        )

    def test_restart_reentry_without_duplicate_and_withdrawal(self):
        self.enroll()
        for n, unit in enumerate((95000, 97000, 95000), 1):
            changed = self.watch("capture", *SOURCE, raw=self.sheet(n, unit))
            self.assertEqual(changed["through"], n + 1)
            self.assertEqual(changed["status"], "changed")
            if n == 1:
                early = self.watch("resume", *DEVICE)
                self.assertEqual(early["pending"]["COFFEE"]["origin"], 2)
        for status in ("updated", "unchanged"):
            result = self.watch("resume", *DEVICE)
            self.assertEqual(result["status"], status)
            self.assertFalse(result["may_display"])
            self.assertEqual(result["unknown"], [])
            self.assertEqual(
                result["pending"],
                {"COFFEE": {"origin": 4, "through": 4, "total": 99000}},
            )
        self.assertEqual(self.watch("withdraw", DEVICE[0])["status"], "withdrawn")
        last = self.watch("resume", *DEVICE, "--checks", "3", "--seconds", "30")
        self.assertEqual(last["status"], "withdrawn")
        self.assertEqual(last["pending"], {})

    def test_publisher_emits_one_byte_only_for_strict_total_drops(self):
        for raw, expected in (
            (self.sheet(0), b""),
            (self.sheet(1), b""),
            (self.sheet(2, 96000, 5000), b""),  # same total
            (self.sheet(3, 95000, 7000), b""),  # lower unit, higher total
            (self.sheet(4, 95000, 4000), b"!"),  # lower shipping only
            (self.sheet(4, 95000, 4000), b""),  # exact retry
            (self.sheet(5, 96000, 4000, 107000), b"!"),  # only BOOK falls
            (self.sheet(6, 94000, 4000, 106000), b"!"),  # both fall
        ):
            self.assertEqual(self.invoke(*PUBLISH, raw=raw), expected)
        self.invoke(*PUBLISH, raw=self.sheet(0), ok=False)
        self.invoke(*PUBLISH, raw=b"invalid\n", ok=False)

    def test_real_pipe_then_timer_recovers_a_lost_drop_after_eof(self):
        self.enroll()
        started = time.monotonic()
        with self.listener(3, 2) as process:
            first = self.event(process, "startup")
            self.assertEqual(first["status"], "unchanged")
            # Direct child-to-child pipe. The sender must commit before wake-up.
            self.invoke(*PUBLISH, raw=self.sheet(1, 95000), output=process.stdin)
            signaled = self.event(process, "signal")
            self.assertEqual(
                signaled["pending"],
                {"COFFEE": {"origin": 2, "through": 2, "total": 99000}},
            )
            # The rise stays silent. Lose the re-entry signal at exactly the
            # previous price. Comparing the two visible prices would miss it.
            self.assertEqual(self.invoke(*PUBLISH, raw=self.sheet(2)), b"")
            self.assertEqual(self.invoke(*PUBLISH, raw=self.sheet(3, 95000)), b"!")
            process.stdin.close()
            timer = self.event(process, "timer")
            self.assertGreaterEqual(time.monotonic() - started, 1.8)
            self.assertEqual(
                timer["pending"],
                {"COFFEE": {"origin": 4, "through": 4, "total": 99000}},
            )
            self.finished(process)
        restart = json.loads(self.invoke(*LISTEN, "--checks", "1"))
        self.assertEqual(restart["reason"], "startup")
        self.assertEqual(restart["result"]["status"], "unchanged")
        self.assertEqual(restart["result"]["pending"], timer["pending"])

    def test_open_idle_pipe_and_burst_then_withdraw(self):
        self.enroll()
        with self.listener(2, 1) as process:
            first = self.event(process, "startup")
            self.assertEqual(self.event(process, "timer"), first)
            self.finished(process)
        # Keep the timer well outside this test's deadline. The first burst is
        # one atomic write, and the next wake must read the withdrawn state.
        with self.listener(5, 30) as process:
            self.event(process, "startup")
            process.stdin.write(b"!" * 64)
            result = self.event(process, "signal")
            self.assertEqual(result["pending"], {})
            self.assertEqual(result["status"], "unchanged")
            self.watch("withdraw", DEVICE[0])
            process.stdin.write(b"!")
            last = self.event(process, "signal")
            self.assertEqual(last["status"], "withdrawn")
            self.assertEqual(last["pending"], {})
            self.finished(process)

    def test_reject_invalid_commands_and_mixed_signal_bytes(self):
        self.enroll()
        for args in (
            ("watch", "resume", *DEVICE, "--age", "1"),
            ("watch", "resume", *DEVICE, "--checks", "0"),
            (*LISTEN, "--checks", "0"),
            (*LISTEN, "--checks", "2", "--seconds", "0"),
            ("wake", "listen", DEVICE[0], SOURCE[0], "Other", "--checks", "1"),
            ("wake", "unknown"),
        ):
            self.invoke(*args, ok=False)
        with self.listener(3, 30) as process:
            self.event(process, "startup")
            self.assertEqual(self.invoke(*PUBLISH, raw=self.sheet(1, 95000)), b"!")
            process.stdin.write(b"!x")
            self.finished(process, ok=False)
        # Invalid input never advanced the watch or consumed its pending work.
        resumed = self.watch("resume", *DEVICE)
        self.assertEqual(resumed["status"], "updated")
        self.assertEqual(resumed["pending"]["COFFEE"]["origin"], 2)
