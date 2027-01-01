"""Validate consent, timing, malformed snapshots and the packaged stdio reader."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_rechecktime_agent as queue


class RecheckAgent(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "queue.json"
        self.now = 1800000000000
        self.doc = queue.example(self.now)
        self.save()

    def save(self):
        replacement = self.root / "new.json"
        replacement.write_text(json.dumps(self.doc), encoding="utf8")
        replacement.replace(self.path)

    def read(self, delta=0):
        with patch.object(queue, "clock", return_value=self.now + delta):
            return queue.read_resource(self.path)

    def test_shifts_withdrawal_and_restarts(self):
        a, b, c, _, _ = self.doc["watches"]
        self.assertEqual(self.read(), {"state": "ready", "items": [{"sku": "OW-A"}]})
        self.assertEqual(len(self.read(60000)["items"]), 2)
        b.update(receivedAt=self.now + 5, hint={"reviewAt": self.now + 3})
        a["state"] = "revoked"
        self.save()
        self.assertEqual(self.read(5)["items"], [{"sku": "OW-B"}])
        b["state"] = "checked"
        c.update(receivedAt=self.now + 7, hint={"reviewAt": self.now + 20})
        self.save()
        self.assertEqual(self.read(19)["items"], [])
        self.assertEqual(self.read(20)["items"], [{"sku": "OW-C"}])
        self.assertEqual(self.read(599399)["items"], [{"sku": "OW-C"}])
        self.assertEqual(self.read(599400), {"state": "ready", "items": []})

    def test_seller_hint_rounding_and_deadline(self):
        entry = self.doc["watches"][0]
        args = ([(1200, 1), (2600, 1), (2600, 2), (5200, 2), (7500, 1)], 8, 5, 1000)
        for close in (3600, 3601, 5000):
            hint = queue.review.hint(*args, close, 600, at=self.now)
            entry.update(hint=hint, until=self.now + close)
            self.save()
            for t in (0, 2999, 3000, 3001, 4399, 4400, 5000):
                due = t >= 3000 and t + 600 < close
                self.assertEqual(
                    self.read(t)["items"], [{"sku": "OW-A"}] if due else []
                )

    def test_invalid_entries_fail_closed(self):
        entry = self.doc["watches"][1]
        original = entry.copy()
        for key, values in {
            "sku": ["ow-a", "=test", "", " x", "name" * 17],
            "state": [1, True, "ACTIVE", None],
            "until": [self.now, False, queue.MAX_MS + 1],
            "receivedAt": [self.now + 1, 0, 1.5],
            "cost": [60001, False, -1],
            "hint": [
                {},
                None,
                {"reviewAt": self.now + 86400001},
                {"reviewAt": True},
                {"reviewAt": self.now, "held": 1},
            ],
            "token": ["secret"],
        }.items():
            for value in values:
                entry.clear()
                entry.update(original)
                entry[key] = value
                self.save()
                with self.subTest(key=key, value=value):
                    self.assertEqual(self.read(), {"state": "hold", "items": []})
        for raw in [
            b"\xff",
            b"{}",
            b"{",
            b"x" * 65537,
            self.path.read_bytes().replace(b'"format":', b'"format": 1, "format":'),
        ]:
            self.path.write_bytes(raw)
            self.assertEqual(self.read()["state"], "hold")

    def test_file_and_clock_changes(self):
        self.assertEqual(queue.read_resource(self.root / "missing")["state"], "hold")
        self.assertEqual(queue.read_resource(self.root)["state"], "hold")
        with patch.object(queue, "clock", side_effect=[self.now, self.now - 1]):
            self.assertEqual(queue.read_resource(self.path)["state"], "hold")
        with patch.object(queue, "clock", side_effect=[self.now, self.now + 60000]):
            self.assertEqual(queue.read_resource(self.path)["state"], "hold")
        with (
            patch.object(queue, "clock", return_value=self.now),
            patch.object(
                queue, "snapshot", side_effect=[self.path.read_bytes(), b"{}"]
            ),
        ):
            self.assertEqual(queue.read_resource(self.path)["state"], "hold")
        if os.name == "posix":
            link = self.root / "alias"
            link.symlink_to(self.path)
            self.assertEqual(queue.read_resource(link)["state"], "hold")
            (self.root / "duplicate").hardlink_to(self.path)
            self.assertEqual(self.read()["state"], "hold")

    def test_cli_and_stdio_are_read_only(self):
        for name, mod in [("review", queue.review), ("agent", queue)]:
            (self.root / f"{name}.py").write_bytes(Path(mod.__file__).read_bytes())

        def cli(*args, stdin=b""):
            return subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", self.root / "agent.py", *args],
                cwd=self.root,
                input=stdin,
                timeout=8,
            )

        demo = cli("example")
        self.path.write_bytes(demo)
        expected = {"state": "ready", "items": [{"sku": "OW-A"}]}
        self.assertEqual(json.loads(cli("check", self.path)), expected)
        requests = [
            ("initialize", {}),
            ("resources/list", {}),
            ("resources/read", {"uri": queue.URI}),
            ("resources/read", {"uri": "file:///other"}),
            ("tools/call", {"name": "accept"}),
            ("resources/write", {}),
        ]
        commands = b"".join(
            (
                json.dumps(
                    {"jsonrpc": "2.0", "id": i, "method": method, "params": params}
                )
                + "\n"
            ).encode()
            for i, (method, params) in enumerate(requests)
        )
        lines = cli("serve", self.path, stdin=commands).splitlines()
        replies = list(map(json.loads, lines))
        self.assertEqual(replies[0]["result"]["capabilities"], {"resources": {}})
        self.assertEqual(replies[1]["result"]["resources"][0]["uri"], queue.URI)
        self.assertEqual(
            json.loads(replies[2]["result"]["contents"][0]["text"]), expected
        )
        for reply in replies[3:]:
            self.assertEqual(reply["error"]["code"], -32601)
        self.assertEqual(self.path.read_bytes(), demo)
