import io
import json
import unittest
import zipfile
from contextlib import nullcontext
from email.message import Message
from unittest.mock import Mock, patch

from optional import catch_renew_switchboard as m
from optional import catch_renew_switchboard_kit as kit
from tools import offerwatch_renew_switchboard as client
from tools import offerwatch_renew_switchboard_server as server


class Switchboard(unittest.TestCase):
    def test_frame(self):
        page = client.api.Page(100, {}, 110, False)
        f = io.BytesIO(server.BEAT + server.HOLD + server.encode(page))
        self.assertEqual(client.frame(f), "beat")
        self.assertEqual(client.frame(f), "hold")
        self.assertEqual(client.frame(f), page)
        with self.assertRaises(ConnectionError):
            client.frame(f)

    def test_bad_stream(self):
        packet = server.encode(client.api.Page(100, {}, None, False))
        for blob in [
            packet[:-1],
            b"id: 7\n" + packet,
            packet.replace(b'"v":1', b'"v":1,"v":1'),
            b"data: " + b" " * client.api.MAX_BYTES + b"{}\n\n",
            b"retry: 1\n\n",
            b"data: {}\n\n",
            b"event: hold\ndata: {1}\n\n",
            b": keepalive\nx\n",
            packet.replace(b"false", b"true"),
        ]:
            with self.assertRaises(ValueError):
                client.frame(io.BytesIO(blob))

    def test_headers(self):
        r = Mock(status=200)
        for key, val in [
            (None, None),
            ("Content-Type", "text/event-stream"),
            ("Location", "/"),
            ("Set-Cookie", "a=b"),
            ("Cart-Token", "x"),
            ("Age", "1"),
            ("Content-Encoding", "gzip"),
            ("Nonce", "x"),
        ]:
            r.headers = h = Message()
            h["Content-Type"] = "text/event-stream; charset=utf-8"
            h["Cache-Control"] = "private, no-store"
            r.getheader = h.get
            if key:
                h[key] = val
                with self.assertRaises(ValueError):
                    client.header(r)
            else:
                client.header(r)
                del h["Cache-Control"]
                with self.assertRaises(ValueError):
                    client.header(r)

    def test_modes(self):
        for quiet, sec, timeout in [([], 2, 6), (["--quiet"], 25, 35)]:
            with (
                patch.object(
                    server,
                    "service",
                    return_value=nullcontext(Mock(server_address=("127.0.0.1", 8765))),
                ) as service,
                patch.object(client.host.cli, "emit"),
            ):
                client.commands(
                    ["hub", "https://shop.invalid", "--directory", "private", *quiet]
                )
                self.assertEqual(service.call_args.kwargs["heartbeat"], sec)
            with (
                patch.object(client.http.client, "HTTPSConnection") as conn,
                patch.object(client, "header"),
            ):
                with client.open_stream("https://shop.invalid", bool(quiet)):
                    self.assertEqual(conn.call_args.kwargs["timeout"], timeout)
                    args = conn.return_value.request.call_args
                    self.assertEqual(args.args, ("GET", "/offerwatch/stream"))
                    self.assertEqual(
                        set(args.kwargs["headers"]), {"Accept", "Cache-Control"}
                    )
                conn.return_value.close.assert_called_once()

    def test_idle(self):
        with patch.object(client.ops, "pending", return_value=[]):
            client.listen(None, self.fail, self.fail, self.fail)

    def test_offline(self):
        rows = []
        client.demo(rows.append)
        self.assertEqual(
            [r["status"] for r in rows], ["added", "waiting", "hold", "candidate"]
        )
        self.assertEqual(rows[-1]["total_krw"], 100000)

    def test_results(self):
        report = m.check()
        for key in ("base", "repeat"):
            self.assertEqual(
                [report[key]["main"][k]["timely"] for k in m.LANES], [0, 1, 1, 7, 6]
            )
        for key in ("base", "repeat", "guard"):
            self.assertEqual(
                sum(
                    v["submitted"]
                    for n in m.EXTRA
                    for v in report[key]["cases"][n].values()
                ),
                0,
            )

    def test_tamper(self):
        for kind in ("screen", "event", "request", "consent"):
            item = m.raw("repeat")["records"][1]
            if kind == "screen":
                item["frames"][42][5] = "wrong"
            elif kind == "event":
                item["agents"]["signal"]["events"][-1][1]["total_krw"] += 1
            elif kind == "request":
                item["requests"].pop()
            else:
                item["adds"]["signal"]["status"] = "not-added"
            with self.assertRaises(ValueError):
                m.audit(item)

    def test_bundle(self):
        blob = kit.check()
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read(kit.SHOP), kit.seller())
            self.assertEqual(z.read(kit.prior.SHOP), kit.prior.seller())
            self.assertEqual(
                z.read("README.ko.md"), kit.source("pilot/renew-switchboard.ko.md")
            )
            self.assertNotIn(b"watch.sqlite", json.dumps(z.namelist()).encode())
