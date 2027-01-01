"""Contract, privacy boundaries, liveness, and recovery without a network."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from email.message import Message
from pathlib import Path
from unittest.mock import Mock, patch

from optional import catch_renew_watchlist_scale as scale
from tools import offerwatch_renew_watchlist as f
from tools import offerwatch_renew_watchlist_agent as a
from tools import offerwatch_renew_watchlist_cli as cli

ORIGIN = "https://shop.example"
T = 1800000000
ROW = [1, "CL-01", 120000, 120000, 5000, True, None, None, None]


def packet(rows, at=T):
    return json.dumps({"items": rows, "v": 1, "at": at}).encode()


def active(now=T + 10):
    return f.decode(packet([ROW[:3] + [95000, 5000, True, 95000, T + 10, T + 15]], now))


class Contract(unittest.TestCase):
    def test_malformed(self):
        for raw in [
            b'{"v":1,"at":1,"items":[],"items":[]}',
            b'{"v":true,"at":1,"items":[]}',
            b"[]",
            packet([ROW] * 101),
            packet([ROW, ROW]),
            packet([ROW, [2, "cl-01", *ROW[2:]]]),
            b" " * 150000,
        ]:
            with self.assertRaises(ValueError):
                f.decode(raw)
        for i, v in enumerate((True, "<em>", 1.5, 0, -1, 1, float("nan"), T, T + 1)):
            row = ROW.copy()
            row[i] = v
            with self.assertRaises(ValueError):
                f.decode(packet([row]))

    def test_bounded(self):
        rows = [[i, str(i), *ROW[2:]] for i in range(1, 101)]
        self.assertEqual(len(f.decode(packet(rows))[1]), 100)
        with self.assertRaises(ValueError):
            f.decode(packet(rows[::-1]))

    def test_origin(self):
        self.assertEqual(f.host(ORIGIN), "shop.example")
        for url in [
            "http://shop.example",
            "https://shop",
            "https://shop.example:443",
            "https://127.0.0.1",
            "https://evil@shop.example",
            ORIGIN + "/",
            "https://a.1",
            ORIGIN + "?cart=x",
            ORIGIN + "#watch",
            ORIGIN + "\n",
        ]:
            with self.assertRaises(ValueError):
                f.host(url)
        for addr in ["169.254.169.254", "127.0.0.1", "::1", "224.0.0.1", "10.1.1.1"]:
            with (
                patch.object(
                    f.socket, "getaddrinfo", return_value=[(0, 0, 0, None, (addr, 443))]
                ),
                self.assertRaises(OSError),
            ):
                f.connect(("shop.example", 443), 1, None)

    def test_wire(self):
        for status, extra in [
            (200, {}),
            (302, {}),
            (200, {"Set-Cookie": "private"}),
            (200, {"Age": "3"}),
            (200, {"Cart-Token": "secret"}),
            (200, {"Cache-Control": "public"}),
        ]:
            conn = Mock()
            r = conn.getresponse.return_value
            r.status = status
            r.headers = Message()
            r.headers["Content-Type"] = "application/json"
            r.getheader = ({"Cache-Control": "no-store"} | extra).get
            r.read.return_value = packet([ROW])
            if status == 200 and not extra:
                self.assertEqual(f.download(conn)[1][1].total, 125000)
            else:
                with self.assertRaises(ValueError):
                    f.download(conn)
            conn.request.assert_called_once_with(
                "GET",
                f.ENDPOINT,
                headers={
                    "Accept": "application/json",
                    "Cache-Control": "no-cache",
                    "Connection": "close",
                },
            )
            conn.close.assert_called_once()

    def test_timing(self):
        for at, now in [(T - 1, T), (T + 1, T), (T, T - 1), (T, T + 3.01)]:
            with self.assertRaises(ValueError):
                f.fresh(T, at, now)
        f.fresh(T, T + 1, T + 1.1)

    def test_notification_result(self):
        for code, out, ok in [
            (0, b"(uint32 2,)\n", True),
            (1, b"(uint32 1,)", False),
            (0, b"hello", False),
            (0, b"(uint32 0,)", False),
        ]:
            with (
                patch(
                    "subprocess.run",
                    return_value=subprocess.CompletedProcess([], code, out),
                ) as call,
                patch.object(f.time, "time", return_value=T + 10),
            ):
                self.assertEqual(f.desktop(active()[1][1], T + 15), ok)
                self.assertFalse(f.desktop(active()[1][1], T + 10.1))
                self.assertEqual(call.call_count, 1)

    def test_demo(self):
        out = io.StringIO()
        with (
            patch.object(sys, "stdout", out),
            patch.object(f, "read", side_effect=AssertionError),
        ):
            cli.demo()
        events = [json.loads(s) for s in out.getvalue().splitlines()]
        self.assertEqual(
            [s["preview"] for s in events if s["status"] == "candidate"], [True]
        )

    def test_cost(self):
        self.assertEqual(json.loads(scale.OUT.read_bytes()), scale.results())
        self.assertEqual(scale.replay(300, 300, True, 150, 5)["candidates"], 4)


class Db(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.db = stack.enter_context(a.state(self.root, ORIGIN))
        self.row = f.decode(packet([ROW]))
        a.add(self.db, 1, "CL-01", 100000, 1, self.row, T)

    def test_permissions(self):
        self.assertEqual(os.stat(self.root / "watch.sqlite").st_mode & 0o777, 0o600)
        for name, site in [
            (self.root, "https://other.example"),
            (self.root / "unsafe", ORIGIN),
            (self.root / "link", ORIGIN),
        ]:
            if name.name == "unsafe":
                name.mkdir()
                name.chmod(0o755)
            if name.name == "link":
                name.symlink_to(self.root)
            with self.assertRaises(ValueError), a.state(name, site):
                pass

    def test_ttl(self):
        self.assertTrue(a.pending(self.db, T + 3599))
        self.assertEqual(a.pending(self.db, T + 3600), [])
        with self.assertRaises(ValueError):
            a.pending(self.db, T)

    def test_registration(self):
        for budget, hours in [
            (True, 1),
            (100000, True),
            (125000, 2),
            (100000, 721),
            (100000, 2),
        ]:
            with self.assertRaises(ValueError):
                a.add(self.db, 1, "CL-01", budget, hours, self.row, T)
        a.remove(self.db, 1)
        with self.assertRaises(ValueError):
            a.add(self.db, 1, "CL-01", 90000, 3, active(), T + 10)

    def test_race(self):
        with a.state(self.root, ORIGIN) as other:
            a.remove(other, 1)
            a.add(other, 1, "CL-01", 100000, 1, self.row, T + 5)
            self.assertEqual(a.decide(self.db, T + 4, active(T + 6), T + 6), [])
            self.assertEqual(len(a.decide(other, T + 10, active(), T + 10)), 1)
            self.assertEqual(a.decide(self.db, T + 10, active(), T + 10.2), [])

    def test_ineligible(self):
        item = active()[1][1]
        for change in [
            {"fee": 5001},
            {"sku": "cl-01"},
            {"stock": False},
            {"start": T},
            {"start": T + 11},
            {"live": 120000},
            {"sale": None, "start": None, "end": None},
        ]:
            self.assertEqual(
                a.decide(
                    self.db, T + 10, (T + 10, {1: item._replace(**change)}), T + 10
                ),
                [],
            )
        self.assertFalse(a.decide(self.db, T + 14, active(T + 14), T + 14.6))
        self.assertTrue(a.pending(self.db, T + 15))

    def test_no_retries_after_unknown(self):
        for outcome in [False, OSError(), subprocess.TimeoutExpired("cmd", 1)]:
            with a.state(
                self.root / ("outcome" + type(outcome).__name__), ORIGIN
            ) as local:
                a.add(local, 1, "CL-01", 100000, 1, self.row, T)
                send = Mock(return_value=False, side_effect=outcome or None)
                event = []
                a.run(local, active, event.append, 30, send, clock=lambda: T + 10)
            self.assertEqual(
                event,
                [
                    {
                        "status": "unconfirmed",
                        "sku": "CL-01",
                        "id": 1,
                        "total_krw": 100000,
                        "as_of": T + 10,
                        "until": T + 15,
                    }
                ],
            )
            with a.state(
                self.root / ("outcome" + type(outcome).__name__), ORIGIN
            ) as resumed:
                self.assertFalse(a.pending(resumed, T + 10))

    def test_cancel_during_request(self):
        def inflight():
            a.remove(self.db, 1)
            return active()

        event = []
        a.run(self.db, inflight, event.append, 30, clock=lambda: T + 10)
        self.assertEqual([j["status"] for j in event], ["waiting"])

    def test_store_down_then_resume(self):
        now = [T]

        def sleep(duration):
            now[0] += duration

        event = []
        a.run(
            self.db,
            Mock(side_effect=[OSError(), active()]),
            event.append,
            10,
            clock=lambda: now[0],
            sleep=sleep,
        )
        self.assertEqual([v["status"] for v in event], ["unavailable", "candidate"])

    def test_shared_times(self):
        row = active()[1][1]
        self.assertEqual(a.wake({1: row}, T, T + 100), T + 10.35)
        self.assertEqual(
            a.wake({1: row, 2: row._replace(id=2, sku="C")}, T, T + 100), T + 10.35
        )

    def test_full_list_one_fetch(self):
        rows = [ROW]
        for i in range(2, 101):
            rows.append([i, f"C-{i}", *ROW[2:]])
            a.add(self.db, i, f"C-{i}", 100000, 1, f.decode(packet(rows[-1:])), T)
        items = {
            i: f.Item(*row)._replace(start=T + 10, end=T + 14, sale=93000, live=93000)
            for i, row in enumerate(rows, 1)
        }
        fetch = Mock(return_value=(T + 10, items))
        events = []
        a.run(self.db, fetch, events.append, 300, clock=lambda: T + 10)
        self.assertEqual(len(events), 100)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual({d["total_krw"] for d in events}, {98000})
