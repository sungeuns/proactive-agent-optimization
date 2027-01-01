"""Local inotify exercise, bounded wait and reconciliation checks."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import shift_watch as sw


def packet(name=b"", mask=0x80, wd=1):
    size = len(name) + 1 if name else 0
    return sw._EVENT.pack(wd, mask, 0, size) + (name + b"\0" if size else b"")


class Wakeups(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "source"
        self.path.mkdir(mode=0o700)

    def test_loss_is_not_silence(self):
        normal = packet(b"11.json")
        for raw in [
            b"",
            normal[:-1],
            normal[:-1] + b"x",
            normal + b"a",
            packet(mask=0x4000, wd=-1),
            normal + packet(mask=0x800),
            packet(mask=0x400),
            packet(mask=0x2000),
            packet(mask=0x8000),
            packet(mask=0x4),
        ]:
            with self.subTest(raw=raw):
                self.assertIsNone(sw._events(raw))
        self.assertEqual(sw._events(normal * 12 + packet(b"2.json", 0x40)), {2, 11})
        for name in (
            b"draft",
            b"0.json",
            b"011.json",
            b"11.json\n",
            b"11.json.tmp",
            b"-1.json",
            b"1.0.json",
            b"../11.json",
            b"1234567890123.json",
            b"x\x80",
        ):
            self.assertEqual(sw._events(packet(name)), set())

    def test_no_listener_rescans_with_timeout_cap(self):
        for error in (ImportError, AttributeError, OSError):
            with (
                patch.object(sw, "_listen", side_effect=error),
                sw.Watch(self.path) as w,
                patch.object(sw.time, "sleep") as sleep,
            ):
                self.assertFalse(w.native)
                self.assertIsNone(w.wait(0.06))
                sleep.assert_called_with(0.06)
                self.assertIsNone(w.wait(1))
                sleep.assert_called_with(0.25)

    def test_listener_lifetime(self):
        with self.assertRaises(ValueError):
            sw.Watch("a\0b")
        listener = sw.Watch(self.path)
        with self.assertRaises(RuntimeError):
            listener.wait(0)
        with listener as w:
            with self.assertRaises(RuntimeError):
                listener.__enter__()
            for timeout in (-1, float("nan"), float("inf")):
                with self.assertRaises(ValueError):
                    w.wait(timeout)
            if w.native:
                self.assertFalse(os.get_inheritable(w._fd))
        self.assertFalse(listener.native)
        with self.assertRaises(RuntimeError):
            listener.wait(0)

    def test_atomic_replacement_no_open_and_no_cross_id(self):
        with sw.Watch(self.path) as w:
            if not w.native:
                self.skipTest("Linux inotify unavailable")
            self.assertEqual(w.wait(0.001), set())
            tmp = self.path / "tmp"
            dest = self.path / "11.json"
            for body in (b"not valid", b"0"):
                tmp.write_bytes(body)
                self.assertEqual(w.wait(0.001), set())
                os.replace(tmp, dest)
                self.assertEqual(w.wait(0.1), {11})
                self.assertEqual(w.wait(0), set())
            dest.rename(self.path / "42.json")
            self.assertEqual(w.wait(0.1), {11, 42})
            (self.path / "42.json").unlink()
            self.assertEqual(w.wait(0.1), {42})

    def test_directory_replaced_triggers_poll_fallback(self):
        with sw.Watch(self.path) as w:
            if not w.native:
                self.skipTest("Linux inotify unavailable")
            self.path.rename(self.path.with_name("old"))
            self.path.mkdir(mode=0o700)
            self.assertIsNone(w.wait(0.1))
            self.assertFalse(w.native)
            self.assertIsNone(w.wait(0))

    def test_malformed_or_read_error_triggers_reconciliation(self):
        for problem in ({"return_value": b""}, {"side_effect": OSError()}):
            with sw.Watch(self.path) as w:
                if not w.native:
                    self.skipTest("Linux inotify unavailable")
                (self.path / "21.json").write_bytes(b"hi")
                with patch.object(sw.os, "read", **problem):
                    self.assertIsNone(w.wait(0.1))
                self.assertFalse(w.native)


class LoadReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json

        from optional import shift_load as model

        cls.m = model
        cls.data = json.loads(model.REPORT.read_bytes())
        cls.fast_data = json.loads(model.FAST.read_bytes())
        cls.rows = model.verify(cls.data)
        cls.fast = model.verify(cls.fast_data, model.EXTRA)

    def test_original_runs(self):
        self.assertEqual(len(self.data["runs"]), 30)
        self.assertEqual(len(self.fast_data["runs"]), 12)
        self.assertEqual(self.rows["4/separate"]["reads"], 352)
        self.assertEqual(self.rows["4/shared"]["reads"], 44)
        self.assertEqual(self.rows["4/stat"]["reads"], 19)
        self.assertEqual(self.rows["4/batch"]["reads"], 35)
        self.assertGreaterEqual(
            self.rows["4/separate"]["reads"], 10 * self.rows["4/batch"]["reads"]
        )
        self.assertLess(
            self.rows["32/separate"]["reads"], 2 * self.rows["32/batch"]["reads"]
        )

    def test_all_latest_with_or_without_intermediate_versions(self):
        for key, row in (self.rows | self.fast).items():
            with self.subTest(key=key):
                self.assertEqual(row["burst"]["received"], 96)
                self.assertEqual(row["resume"]["by_100ms"], 96)
                self.assertEqual(row["outage"]["by_100ms"], 0)
                self.assertEqual(row["spaced"]["received"], row["spaced"]["target"])
        self.assertEqual(self.rows["4/batch"]["sent"], 192)
        self.assertEqual(self.rows["4/watch"]["sent"], 1024)
        self.assertEqual(self.rows["4/shared"]["burst"]["by_100ms"], 0)
        self.assertEqual(self.rows["4/watch"]["burst"]["by_100ms"], 96)
        self.assertEqual(self.rows["32/stat"]["burst"]["by_100ms"], 15)

    def test_faster_polling_also_meets_deadline(self):
        for row in self.fast.values():
            self.assertEqual(row["burst"]["by_100ms"], 96)
        for n in (4, 32):
            self.assertLess(
                self.fast[f"{n}/stat80"]["cpu_ms"], self.fast[f"{n}/batch40"]["cpu_ms"]
            )
            self.assertGreater(
                self.fast[f"{n}/stat80"]["burst"]["p95_us"],
                self.fast[f"{n}/batch40"]["burst"]["p95_us"],
            )

    def test_reject_altered_evidence(self):
        from copy import deepcopy

        for action in (
            "clock",
            "sequence",
            "watch",
            "workers",
            "negative",
            "duplicate",
            "missing",
        ):
            item = deepcopy(self.data)
            run = item["runs"][0]
            if action == "watch":
                item["watch"] = "0" * 64
            if action == "clock":
                run["restart_us"] = 0
            if action == "workers":
                run["workers"] += 1
            if action == "sequence":
                run["events"][0][2] += 1
            if action == "duplicate":
                run["events"][0][4].append(500000)
            if action == "negative":
                run["costs"]["start"][0] = -1
            if action == "missing":
                item["runs"].pop()
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.m.verify(item)
