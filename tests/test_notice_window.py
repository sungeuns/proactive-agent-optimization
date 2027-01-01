"""Boundary and race checks for the two window policies and their offline kit."""

import io
import json
import subprocess
import sys
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from tools import notice_demo
from tools import notice_kit as kit
from tools.notice import Edit
from tools.notice_window import Window


class Windows(unittest.TestCase):
    def make(self, mode="room"):
        self.wall, self.mono = 1000, 10
        display = Mock()
        display.deliver.return_value = True
        return Window(
            [[12, "A", 100000], [10, "B", 100000]],
            display,
            mode,
            clock=lambda: self.wall,
            mono=lambda: self.mono,
        )

    def elapsed(self, ms):
        self.wall, self.mono = 1000 + ms, 10 + ms

    def test_width_and_exact_release(self):
        for mode in ("room", "pace"):
            for width in (1, 599, 600, 1199, 1200, 1201, 15000):
                with self.subTest(mode=mode, width=width):
                    gate = self.make(mode)
                    end = 1000 + width
                    if width >= 1200:
                        for dt in (0, 599):
                            self.elapsed(dt)
                            self.assertIsNone(gate.ready(1000, end))
                            self.assertFalse(gate.confirm())
                        self.elapsed(600)
                    self.assertIs(gate.ready(1000, end), True)
                    self.assertTrue(gate.confirm())
                    with self.assertRaises(ValueError):
                        gate.ready(1000, end)
                    self.elapsed(width)
                    self.assertFalse(gate.confirm())

    def test_late_first_poll_uses_original_window_and_exclusive_deadline(self):
        for mode in ("pace", "room"):
            for delay, expected in (
                (599, None),
                (600, True),
                (1199, True),
                (1200, False),
            ):
                with self.subTest(mode=mode, delay=delay):
                    gate = self.make(mode)
                    self.elapsed(delay)
                    self.assertIs(gate.ready(1000, 2200), expected)

    def test_invalid_window_and_rebinding(self):
        with self.assertRaises(ValueError):
            self.make("after")
        gate = self.make()
        for start, end in (
            (True, 1001),
            (1000, 2000.0),
            (1000, 1000),
            (1000, 999),
            (1000, 16001),
        ):
            with self.assertRaises(ValueError):
                gate.ready(start, end)
        self.assertIsNone(gate.ready(1000, 2200))
        for args in ((1001, 2201), (1000, 2199), (1000, 2201)):
            with self.assertRaises(ValueError):
                gate.ready(*args)

    def test_only_watched_terminal_can_end_pause_early_and_never_before_ready(self):
        for mode in ("room", "pace"):
            for phase in ("saved", "unchanged"):
                gate = self.make(mode)
                gate.receive(Edit.new([99]).packet(phase))
                self.assertIsNone(gate.ready(1100, 2300))
                self.elapsed(100)
                self.assertIsNone(gate.ready(1100, 2300))
                ticket = Edit.new([10])
                for p in (phase, phase, "opening"):
                    gate.receive(ticket.packet(p))
                self.assertTrue(gate.ready(1100, 2300))
                gate = self.make(mode)
                gate.receive(ticket.packet(phase))
                self.assertIsNone(gate.ready(1100, 2300))
                self.elapsed(100)
                self.assertTrue(gate.ready(1100, 2300))

    def test_interleaved_openings_remain_pending_until_last_reply(self):
        a, b = Edit.new([12]), Edit.new([10])
        for mode in ("room", "pace"):
            gate = self.make(mode)
            for ticket in (a, b, b):
                gate.receive(ticket.packet("opening"))
            self.assertIsNone(gate.ready(1000, 2200))
            self.elapsed(600)
            if mode == "pace":
                self.assertTrue(gate.ready(1000, 2200))
                continue
            for phase in ("saved", "saved", "opening"):
                gate.receive(a.packet(phase))
                self.assertIsNone(gate.ready(1000, 2200))
            self.elapsed(1199)
            gate.receive(b.packet("unchanged"))
            self.assertTrue(gate.ready(1000, 2200))

    def test_expiry_on_either_clock_and_late_reply(self):
        for wall, mono in ((2200, 1209), (2199, 1210), (2200, 1210)):
            gate = self.make()
            ticket = Edit.new([12])
            gate.receive(ticket.packet("opening"))
            self.assertIsNone(gate.ready(1000, 2200))
            self.wall, self.mono = wall, mono
            gate.receive(ticket.packet("saved"))
            self.assertIs(gate.ready(1000, 2200), False)
            gate.receive(ticket.packet("saved"))
            self.assertFalse(gate.confirm())
            gate.display.deliver.assert_not_called()

    def test_conflicting_completion_or_stop_while_waiting(self):
        for reason in ("stop", "conflict", "bad", "rollback"):
            gate = self.make()
            self.assertIsNone(gate.ready(1000, 2200))
            if reason == "stop":
                gate.stop()
            elif reason == "conflict":
                ticket = Edit.new([10])
                for phase in ("saved", "unchanged"):
                    gate.receive(ticket.packet(phase))
            elif reason == "bad":
                gate.receive(b"{}")
            else:
                self.wall -= 1
            self.assertIs(gate.ready(1000, 2200), False)
            self.assertFalse(gate.confirm())

    def test_simultaneous_release_single_winner(self):
        gate = self.make()
        self.assertIsNone(gate.ready(1000, 2200))
        self.elapsed(600)
        start = threading.Barrier(2)

        def poll():
            start.wait(timeout=3)
            try:
                return gate.ready(1000, 2200)
            except ValueError:
                return "used"

        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(poll) for _ in range(2)]
            self.assertCountEqual([f.result() for f in futures], [True, "used"])

    def test_either_order_of_opening_and_release_protects_ranked_result(self):
        for opening_first in (True, False):
            gate = self.make()
            self.elapsed(600)
            packet = Edit.new([12]).packet("opening")
            if opening_first:
                gate.receive(packet)
                self.assertIsNone(gate.ready(1000, 2200))
            else:
                self.assertTrue(gate.ready(1000, 2200))
                gate.receive(packet)
            result = {
                "state": "checked",
                "alerts": [{"sku": "B", "checked": 1600, "show_by": 1700}],
            }
            self.assertFalse(gate.deliver(result))
            gate.display.deliver.assert_not_called()


class Kit(unittest.TestCase):
    def test_nested_source_and_documentation(self):
        raw = kit.package()
        self.assertEqual(raw, kit.package())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), sorted(set(z.namelist())))
            for name in z.namelist():
                self.assertFalse(Path(name).is_absolute() or ".." in Path(name).parts)
            for src in ("notice", "notice_window", "notice_demo", "notice_owner"):
                name = f"tools/{src}.py"
                self.assertEqual(z.read(name), (kit.ROOT / name).read_bytes())
            for name, src in (
                ("README", "notice"),
                ("handoff", "handoff"),
                ("packing", "packing"),
            ):
                self.assertEqual(
                    z.read(f"{name}.ko.md"),
                    (kit.ROOT / f"pilot/{src}.ko.md").read_bytes(),
                )
            inner = z.read("OfferWatch-Handoff.zip")
            self.assertEqual(inner, kit.handoff_kit.package())
            with zipfile.ZipFile(io.BytesIO(inner)) as base:
                self.assertIsNone(base.testzip())
                self.assertIn("docs/next.ko.html", base.namelist())
                for p in ("next", "sprint", "select"):
                    self.assertIn(f"offerwatch-{p}/offerwatch-{p}.php", base.namelist())
                for path in base.namelist():
                    if path.startswith("tools/"):
                        self.assertEqual(base.read(path), z.read(path))

    def test_isolated_archive_demo_and_expected_30_paths(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / kit.ZIP.name
            path.write_bytes(kit.package())
            run = subprocess.run(
                [sys.executable, "-I", "-B", str(path), "demo"],
                cwd=tmp,
                env={"HOME": tmp, "LANG": "C.UTF-8", "TMPDIR": tmp},
                check=True,
                capture_output=True,
                timeout=15,
            )
            self.assertEqual(list(Path(tmp).iterdir()), [path])
        actual = json.loads(run.stdout)
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("socket.getaddrinfo", side_effect=AssertionError),
        ):
            self.assertEqual(actual, notice_demo.demo())
        self.assertIs(actual["offline"], True)
        expected = {
            "raise": ("AABBBB", [330, 330, 930, 680, 680, 680]),
            "waive": ("BBAAAA", [330, 330, 930, 680, 680, 680]),
            "urgent": ("AA-AAA", [330, 330, None, 330, 330, 330]),
            "cancel": ("AAAAAA", [330, 330, 930, 680, 680, 680]),
            "lost": ("AAB-B-", [330, 330, 930, None, 930, None]),
        }
        self.assertEqual(set(actual["cases"]), set(expected))
        for case, (choices, times) in expected.items():
            rows = actual["cases"][case]
            self.assertEqual(
                [r["mode"] for r in rows],
                ["plain", "after", "timer", "notice", "pace", "room"],
            )
            for r, sku, when in zip(rows, choices, times, strict=True):
                with self.subTest(case=case, mode=r["mode"]):
                    closed = case in ("raise", "waive") and r["mode"] == "after"
                    self.assertEqual(r["screen"], None if sku == "-" else "LEAD-" + sku)
                    self.assertEqual(r.get("first_ms"), when)
                    self.assertEqual(r["requests"], 2 if sku == "-" else 5)
                    self.assertEqual(
                        r["state"], "not-ready" if sku == "-" else "checked"
                    )
                    self.assertEqual(r["restart"], "done")
                    self.assertIs(r["withdrawn"], closed)
                    self.assertEqual(r.get("closed_ms"), 350 if closed else None)
