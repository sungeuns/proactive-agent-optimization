"""The seller can expose one public FirstWindow signal, never a private watch."""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import offerwatch_renew_firstwindow_mcp as server

origin, signal = server.origin, server.signal


class FirstWindowMCP(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve() / "public.json"
        self.doc = signal.app.sample()
        self.initial = signal.publish(self.doc)
        self.publish(self.initial)
        self.session = server.Session(self.path)
        self.head = self.initial["now"]
        self.uri = {"uri": server.URI}

    def publish(self, data):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        tmp = self.path.with_suffix(".new")
        with tmp.open("xb") as f:
            f.write(raw)
        tmp.replace(self.path)

    def advance(self, fee=5001):
        seq, at, price, _, end = self.doc["rows"][-1]
        self.doc["rows"].append([seq + 1, at, price, fee, end])
        return signal.publish(self.doc)

    def call(self, method="resources/read", params=None, key=1):
        params = self.uri if params is None else params
        return self.session.handle(
            {
                "jsonrpc": "2.0",
                "method": method,
                "id": key,
                "params": params
                | {"_meta": {origin.PROTOCOL: origin.CURRENT, origin.CAPS: {}}},
            }
        )

    def subscribe(self, key):
        reply = self.call(
            "subscriptions/listen",
            {"notifications": {"resourceSubscriptions": [server.URI]}},
            key,
        )
        self.assertEqual(reply["method"], "notifications/subscriptions/acknowledged")

    def read(self):
        result = self.call()["result"]["contents"]
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["uri"], server.URI)
        return json.loads(result[0]["text"])

    def reject(self, doc):
        self.publish(doc)
        self.assertEqual(self.call()["error"]["code"], -32603)
        self.assertEqual(self.session.updates(), [])

    def test_one_json_resource(self):
        self.assertEqual(self.read(), self.initial)
        self.assertEqual(
            self.call("resources/list", {})["result"]["resources"], [origin.RESOURCE]
        )
        for params in (
            {"uri": self.path.as_uri()},
            self.uri | {"after": 2},
            self.uri | {"limit": 99999},
            self.uri | {"sku": "INBOX-0"},
        ):
            self.assertIn("error", self.call(params=params))
        self.assertEqual(self.call("tools/list", {})["error"]["code"], -32601)

    def test_invalid_file_and_private_keys(self):
        self.subscribe(92)
        for field in (
            "after",
            "cart",
            "limit",
            "budget",
            "shop",
            "token",
            "Cart-Token",
            "watch",
            "rows",
            "previous",
            "shipping_address",
        ):
            self.reject(self.initial | {field: "private"})
        self.reject(self.initial | {"sku": "INBOX-1"})
        self.reject(self.initial | {"currency": "USD"})
        self.reject(self.initial | {"now": [True, *self.head[1:]]})
        self.reject(self.initial | {"recent": [[self.head[0], 1]]})
        self.reject(self.initial | {"ends": [[2, 9, 8]]})
        self.reject(self.initial | {"recent": []})
        self.reject({"hint": self.initial})
        for raw in (
            b"",
            b"\xff",
            b"{",
            b"[" * 5000,
            b" " * (server.LIMIT + 1),
            b'{"sku":"INBOX-0",' + json.dumps(self.initial).encode()[1:],
        ):
            self.reject(raw)
        self.publish(self.initial)
        self.assertEqual(self.read(), self.initial)
        self.assertEqual(self.session.updates(), [])

    def test_read_does_not_consume_updates(self):
        self.subscribe(71)
        self.subscribe("other")
        newer = self.advance()
        self.assertEqual(newer["now"][1], self.head[1])
        self.publish(newer)
        self.assertEqual(self.read(), newer)
        self.assertEqual(
            self.session.updates(),
            [
                origin.notice("notifications/resources/updated", k, uri=server.URI)
                for k in (71, "other")
            ],
        )
        self.assertEqual(self.session.updates(), [])
        self.publish(dict(reversed(list(newer.items()))))
        self.assertEqual(self.session.updates(), [])

    def test_no_rewind_or_rewrite(self):
        self.subscribe("sub")
        changed = deepcopy(self.initial)
        changed["now"][4] += 1
        self.reject(changed)
        self.reject(self.initial | {"recent": self.initial["recent"][1:]})
        newer = self.advance()
        rolled = deepcopy(newer)
        rolled["now"][1] -= 1
        self.reject(rolled)
        self.publish(newer)
        self.assertEqual(len(self.session.updates()), 1)
        self.reject(self.initial)
        self.assertEqual(self.session.at, newer["now"][0])
        self.advance(6100)
        latest = self.advance(5000)
        self.publish(latest)
        self.assertEqual(len(self.session.updates()), 1)
        self.assertEqual(self.read(), latest)

    def test_absolute_regular_file_only(self):
        with self.assertRaises(ValueError):
            server.Session("public.json")
        with self.assertRaises(ValueError):
            server.Session(self.path.parent)
        link = self.path.with_name("link")
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            server.Session(link)
        os.link(self.path, self.path.with_name("hard"))
        self.assertIn("error", self.call())
        self.publish(self.initial)
        self.assertEqual(self.read(), self.initial)
        with patch.object(origin, "signature", side_effect=[(1,), (1,), (2,), (2,)]):
            self.assertIn("error", self.call())

    def test_startup_accepts_one_absolute_path(self):
        for args in ([], ["relative"], [str(self.path), "extra"]):
            err = io.StringIO()
            with patch.object(sys, "argv", ["mcp", *args]), redirect_stderr(err):
                self.assertEqual(server.main(), 2)
            self.assertEqual(err.getvalue(), "hold\n")
