"""Offline notice protocol, ranked choices, clock boundaries and a private child pipe."""

import json
import select
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import Mock, patch

from tools import notice as n
from tools import notice_owner as owner

# Deliberately not sorted by item ID. A outranks B outranks C.
WATCH = [[12, "A", 100000], [10, "B", 100000], [11, "C", 100000]]
TOKEN = "a" * 32
WAIT = {"state": "wait-ready", "before": 2300, "id": TOKEN}
CONFIRM = {"state": "confirm-ready", "before": 1500, "id": "b" * 32}
DONE = {"state": "empty", "next": None, "alerts": [], "hide": []}


def decision(sku="B", checked=1000, by=1250):
    return DONE | {
        "state": "checked",
        "alerts": [
            {
                "number": 1,
                "sku": sku,
                "total": 100000,
                "checked": checked,
                "show_by": by,
                "hide_by": 9000,
                "expires": 10000,
            }
        ],
    }


class Model:
    def __init__(self, mode="notice"):
        self.wall = 1000
        self.mono = 20
        self.display = Mock()
        self.display.deliver.return_value = True
        self.gate = n.Gate(
            WATCH, self.display, mode, clock=lambda: self.wall, mono=lambda: self.mono
        )

    def advance(self, dt):
        self.wall += dt
        self.mono += dt


class Packets(unittest.TestCase):
    def test_merchant_phases_bracket_exactly_one_save(self):
        for changed in (True, False):
            log = []

            def announce(raw, log=log):
                edit, phase = n.Edit.read(raw)
                log.append((edit, phase))

            def save(log=log, changed=changed):
                log.append("saved locally")
                return changed

            self.assertIs(n.publish([10, 12], announce, save), changed)
            first = log[0][0]
            self.assertEqual(first.items, (10, 12))
            self.assertRegex(first.ticket, r"^[0-9a-f]{32}$")
            self.assertEqual(
                log,
                [
                    (first, "opening"),
                    "saved locally",
                    (first, "saved" if changed else "unchanged"),
                ],
            )

    def test_save_failure_does_not_close_pending_edit(self):
        for save in (Mock(side_effect=OSError), Mock(return_value=1)):
            log = []
            with self.assertRaises((OSError, ValueError)):
                n.publish([12], log.append, save)
            self.assertEqual([n.Edit.read(raw)[1] for raw in log], ["opening"])
        save = Mock()
        with self.assertRaises(OSError):
            n.publish([12], Mock(side_effect=OSError), save)
        save.assert_not_called()

    def test_ids_require_canonical_bounded_nonempty_sets(self):
        self.assertEqual(n.ids([1, 2**31 - 1]), (1, 2**31 - 1))
        for values in (
            [],
            [True],
            [1.0],
            [0],
            [2**31],
            [12, 10],
            [10, 10],
            (1,),
            list(range(1, 12)),
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                n.Edit.new(values)
        with self.assertRaises(ValueError):
            n.Edit.new([1]).packet("not-saved")

    def test_malformed_packet_ends_permission(self):
        raw = n.Edit.new([10]).packet("opening")
        first = json.loads(raw)
        bad = [
            b"",
            raw.decode(),
            b"\xff",
            b" " * 513,
            b'{"items":[],"items":[]}',
            raw[:-1] + b',"phase":"opening"}',
        ]
        for override in (
            {"format": "other"},
            {"extra": 1},
            {"items": [False]},
            {"phase": "done"},
            {"edit": "0" * 33},
            {"edit": "F" * 32},
            {"edit": []},
            {"items": [12, 11]},
        ):
            bad.append(n.c.compact(first | override))
        for packet in bad:
            with self.subTest(packet=packet):
                model = Model()
                model.gate.receive(packet)
                self.assertFalse(model.gate.ready(1000, 2000))
                self.assertTrue(model.gate.stopped)
                model.display.deliver.assert_not_called()


class Gate(unittest.TestCase):
    def test_authority_and_mutating_wait_are_rejected(self):
        for watch in ([], WATCH + [WATCH[0]], WATCH + [[13, "B", 20]], [[10, "", 3]]):
            with self.assertRaises(ValueError):
                n.Gate(watch, Mock())
        with self.assertRaises(ValueError):
            n.Gate(WATCH, Mock(), "invalid")
        g = Model().gate
        self.assertFalse(g.confirm())
        self.assertFalse(g.deliver(decision()))
        for args in ((1, 1), (1501, 1500), (0, 15001), (True, 20), (1, 1.5)):
            with self.assertRaises(ValueError):
                g.ready(*args)
        self.assertIsNone(g.ready(1100, 2100))
        with self.assertRaises(ValueError):
            g.ready(1100, 2200)
        g.stop()
        self.assertFalse(g.ready(1100, 2100))
        self.assertFalse(g.confirm())

    def test_wall_and_monotonic_limits_are_exclusive(self):
        for change in ("wall", "mono"):
            m = Model()
            g = m.gate
            self.assertTrue(g.ready(1000, 1100))
            with self.assertRaises(ValueError):
                g.ready(1000, 1100)
            m.advance(99)
            self.assertTrue(g.confirm())
            setattr(m, change, getattr(m, change) + 1)
            self.assertFalse(g.confirm())
            self.assertFalse(g.deliver(decision()))
            m.display.deliver.assert_not_called()
        for change in ("wall", "mono"):
            for amount in (-1, 1001):
                m = Model()
                m.gate.ready(1000, 12000)
                setattr(m, change, getattr(m, change) + amount)
                m.gate.poll()
                self.assertTrue(m.gate.stopped)
                self.assertFalse(m.gate.confirm())

    def test_timer_has_no_authority_at_deadline(self):
        m = Model("timer")
        self.assertIsNone(m.gate.ready(1000, 1600))
        m.advance(600)
        self.assertFalse(m.gate.ready(1000, 1600))
        other = Model("timer")
        other.advance(599)
        self.assertIsNone(other.gate.ready(1000, 1601))
        other.advance(1)
        self.assertTrue(other.gate.ready(1000, 1601))

    def test_two_pending_changes_duplicates_and_cancel(self):
        m = Model()
        e1, e2 = n.Edit.new([10]), n.Edit.new([12])
        g = m.gate
        for edit in (e1, e2, e1):
            g.receive(edit.packet("opening"))
        self.assertIsNone(g.ready(1000, 2000))
        for phase in ("saved", "saved", "opening"):
            g.receive(e1.packet(phase))
        self.assertIsNone(g.ready(1000, 2000))
        g.receive(e2.packet("unchanged"))
        self.assertTrue(g.ready(1000, 2000))
        g.receive(e1.packet("saved"))
        self.assertTrue(g.deliver(decision()))
        g.receive(e2.packet("opening"))
        self.assertFalse(g.stopped)
        g.receive(e2.packet("saved"))
        self.assertTrue(g.stopped)

    def test_out_of_order_and_lost_terminal(self):
        for phase in ("saved", "unchanged"):
            g = Model().gate
            e = n.Edit.new([12])
            g.receive(e.packet(phase))
            g.receive(e.packet("opening"))
            self.assertTrue(g.ready(1000, 1100))
        m = Model()
        m.gate.receive(n.Edit.new([10]).packet("opening"))
        self.assertIsNone(m.gate.ready(1000, 1100))
        m.advance(100)
        self.assertFalse(m.gate.ready(1000, 1100))

    def test_topic_identity_and_history_bound(self):
        g = Model().gate
        g.receive(n.Edit(TOKEN, (12,)).packet("opening"))
        g.receive(n.Edit(TOKEN, (10,)).packet("saved"))
        self.assertTrue(g.stopped)
        g = Model().gate
        for i in range(32):
            g.receive(n.Edit(f"{i:032x}", (10,)).packet("unchanged"))
        g.receive(n.Edit(TOKEN, (7,)).packet("saved"))
        self.assertFalse(g.stopped)
        g.receive(n.Edit(TOKEN, (10,)).packet("saved"))
        self.assertTrue(g.stopped)

    def test_post_release_change_only_matters_to_ranked_prefix(self):
        for sku, blocked in (("A", {12}), ("B", {10, 12}), ("C", {10, 11, 12})):
            for item in (10, 11, 12, 17):
                for phase in ("opening", "saved", "unchanged"):
                    for prior in (True, False):
                        model = Model()
                        g = model.gate
                        self.assertTrue(g.ready(1000, 2000))
                        packet = n.Edit.new([item]).packet(phase)
                        block = item in blocked and phase != "unchanged"
                        if prior:
                            g.receive(packet)
                        self.assertIs(g.deliver(decision(sku)), not (prior and block))
                        if not prior:
                            g.receive(packet)
                            self.assertIs(g.stopped, block)
                        self.assertFalse(g.deliver(decision(sku)))

    def test_no_show_after_revoke_or_cancelled_postrelease_opening(self):
        for mode in n.MODES:
            m = Model(mode)
            g = m.gate
            if mode == "timer":
                m.advance(600)
            self.assertTrue(g.ready(1000, 2400))
            e = n.Edit.new([12])
            g.receive(e.packet("opening"))
            g.receive(e.packet("unchanged"))
            self.assertIs(g.deliver(decision(by=1850)), mode != "notice")
            g.stop()
            self.assertFalse(g.deliver(decision(by=1850)))

    def test_display_permission_is_single_use_even_on_failure(self):
        for obj in (
            DONE,
            decision("other"),
            decision(checked=1001),
            decision(checked=700, by=999),
            decision() | {"alerts": [{}, {}]},
        ):
            g = Model().gate
            g.ready(1000, 2000)
            self.assertFalse(g.deliver(obj))
            self.assertFalse(g.deliver(decision()))
        model = Model()
        model.gate.ready(1000, 2000)
        model.display.deliver.return_value = False
        self.assertFalse(model.gate.deliver(decision()))
        self.assertFalse(model.gate.deliver(decision()))
        model.display.deliver.assert_called_once()

    def test_concurrent_deliver_and_relevant_edit(self):
        model = Model()
        g = model.gate
        g.ready(1000, 2000)
        barrier = threading.Barrier(5)

        def deliver():
            barrier.wait(timeout=3)
            return g.deliver(decision())

        with ThreadPoolExecutor(5) as pool:
            results = [pool.submit(deliver) for _ in range(5)]
        self.assertEqual(sum(f.result() for f in results), 1)
        g.receive(n.Edit.new([12]).packet("opening"))
        self.assertTrue(g.stopped)
        model.display.stop.assert_called_once()

    def test_inflight_display_is_closed_when_edit_is_already_waiting(self):
        entered, release, edit = threading.Event(), threading.Event(), threading.Event()
        m = Model()
        g = m.gate
        g.ready(1000, 2000)

        def send(_):
            entered.set()
            return release.wait(2)

        def interrupt():
            edit.set()
            g.receive(n.Edit.new([12]).packet("saved"))

        m.display.deliver.side_effect = send
        with ThreadPoolExecutor(2) as pool:
            d = pool.submit(g.deliver, decision())
            self.assertTrue(entered.wait(2))
            change = pool.submit(interrupt)
            self.assertTrue(edit.wait(2))
            release.set()
            self.assertTrue(d.result(timeout=2))
            change.result(timeout=2)
        self.assertTrue(g.stopped)
        m.display.stop.assert_called_once()

    def test_window_boundary_crossed_during_last_permission_check(self):
        for wall, steady in ((1100, 119), (1099, 120), (1098, 119), (1099, 118)):
            m = Model()
            g = m.gate
            g.ready(1000, 1100)
            g.clock = Mock(side_effect=(1099, wall))
            g.mono = Mock(side_effect=(119, steady))
            self.assertFalse(g.deliver(decision()))
            m.display.deliver.assert_not_called()

    def test_timer_and_after_only_follow_committed_changes(self):
        for mode in ("timer", "after", "plain"):
            m = Model(mode)
            g = m.gate
            if mode == "timer":
                m.advance(600)
            self.assertTrue(g.ready(1000, 2500))
            e = n.Edit.new([10])
            g.receive(e.packet("opening"))
            self.assertTrue(g.deliver(decision(by=2000)))
            g.receive(e.packet("saved"))
            self.assertEqual(g.stopped, mode != "plain")


# Each child emits only a fixed local transcript. No shell, sockets or desktop.
@contextmanager
def child(code):
    script = "import json, os, sys, time\n" + code
    with subprocess.Popen(
        [sys.executable, "-I", "-S", "-B", "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={},
        bufsize=0,
    ) as proc:
        try:
            if not select.select([proc.stdout], [], [], 3)[0]:
                raise RuntimeError("fixture never wrote a byte")
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)


def emit(obj):
    raw = n.c.compact(obj) + b"\n"
    return f"os.write(1,{raw!r})\n"


def exchange(obj, yes=True):
    expected = {"ready": obj["id"] if yes else False}
    return emit(obj) + f"assert json.loads(sys.stdin.buffer.readline())=={expected!r}\n"


class Adapter(unittest.TestCase):
    def collect(self, code, model=None, window=lambda: (1000, 2000), timeout=2):
        m = model or Model()
        trace = []
        with child(code) as proc, patch.object(owner.c, "millis", return_value=1000):
            result = owner.collect(proc, m.gate, window, trace=trace, timeout=timeout)
            self.assertEqual(proc.returncode, 0)
        return result, trace

    def test_split_valid_line_two_distinct_permissions_and_single_display(self):
        m = Model()
        s = exchange(WAIT)
        payload = n.c.compact(WAIT) + b"\n"
        s = s.replace(
            emit(WAIT),
            f"os.write(1,{payload[:9]!r})\ntime.sleep(.02)\nos.write(1,{payload[9:]!r})\n",
        )
        data, trace = self.collect(s + exchange(CONFIRM) + emit(decision()), m)
        self.assertEqual(
            trace,
            [
                ["wait-ready", 1000, 2300, True, 1000],
                ["confirm-ready", 1000, 1500, True, 1000],
            ],
        )
        self.assertTrue(m.gate.deliver(data))
        self.assertFalse(m.gate.deliver(data))

    def test_denied_gate_cannot_be_followed_by_checked(self):
        expired = WAIT | {"before": 1000}
        for program in (
            exchange(expired, False) + emit(decision()),
            exchange(expired, False) + emit(CONFIRM),
            exchange(WAIT)
            + exchange(CONFIRM | {"before": 1000}, False)
            + emit(decision()),
            exchange(WAIT) + emit(decision()),
            emit(decision()),
        ):
            with self.assertRaises(ValueError):
                self.collect(program)
        refused = DONE | {"state": "not-ready"}
        result, trace = self.collect(exchange(expired, False) + emit(refused))
        self.assertEqual(result, refused)
        self.assertFalse(trace[0][3])

    def test_owner_rejects_wrong_order_token_reuse_and_injected_lines(self):
        malformed = (
            emit(CONFIRM),
            exchange(WAIT) + emit(WAIT),
            exchange(WAIT) + emit(CONFIRM | {"id": TOKEN}),
            emit(WAIT | {"before": True}),
            emit(WAIT | {"id": "0" * 31}),
            emit(WAIT | {"id": "A" * 32}),
            emit(WAIT | {"key": "other"}),
            exchange(WAIT) + exchange(CONFIRM) + emit(CONFIRM | {"id": "c" * 32}),
            emit(DONE) + emit(DONE),
            emit(DONE) + "sys.exit(1)\n",
            'os.write(1,b"x"*4097)\n',
            'os.write(1,b\'{"state":"empty","state":"checked"}\\n\')\n',
            'os.write(1,b\'{"state":"empty"}\')\n',
        )
        for program in malformed:
            with self.subTest(program=program), self.assertRaises(ValueError):
                self.collect(program)

    def test_partial_pipe_and_unclosed_stdout_have_bounded_wait(self):
        for first in ("os.write(1,b'{\"state\":')\n", emit(DONE)):
            # A blocking readline/read would wait for natural child exit instead.
            with child(first + "time.sleep(2)\n") as proc:
                with self.assertRaises(ValueError):
                    owner.collect(
                        proc, Model().gate, lambda: (1000, 2000), timeout=0.07
                    )
                self.assertLess(proc.returncode, 0)

    def test_crossing_timeout_while_window_or_gate_executes_writes_nothing(self):
        def expensive():
            time.sleep(0.05)
            return (1000, 2000)

        for stall in ("window", "ready"):
            model = Model()
            if stall == "ready":
                model.gate.ready = Mock(side_effect=lambda *_: bool(expensive()))
            window = expensive if stall == "window" else lambda: (1000, 2000)
            trace = []
            with (
                child(emit(WAIT) + "time.sleep(2)\n") as proc,
                patch.object(owner.c, "millis", return_value=1000),
            ):
                with self.assertRaises(ValueError):
                    owner.collect(proc, model.gate, window, trace=trace, timeout=0.02)
                self.assertEqual(trace, [])
                self.assertLess(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
