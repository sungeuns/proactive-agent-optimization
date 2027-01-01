"""Exercise the public board and its stdio transport without an installed SDK."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from select import select
from unittest.mock import patch

from tools import offerwatch_catch_origin_mcp as mcp

URI = mcp.URI
META = {mcp.PROTOCOL: mcp.CURRENT, mcp.CAPS: {}}


def rpc(method, key=1, **params):
    return {"jsonrpc": "2.0", "method": method, "id": key, "params": params}


def modern(method, key=1, **params):
    return rpc(method, key, _meta=META, **params)


def listen(key):
    return modern(
        "subscriptions/listen", key, notifications={"resourceSubscriptions": [URI]}
    )


def snapshot(at=10, episode="E1", **extra):
    return {
        "version": 1,
        "store": "Shop",
        "currency": "KRW",
        "channel": "mobile",
        "at": at,
        "offers": [
            {
                "sku": "S1",
                "episode": episode,
                "active": True,
                "price": 99000,
                "start": 1,
                "end": 50,
            }
        ],
        **extra,
    }


def line(data):
    return json.dumps(data).encode() + b"\n"


class BoardServer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "public-offers.json"
        self.publish(snapshot())
        self.session = mcp.Session(self.path)
        self.handle = self.session.handle

    def publish(self, data):
        new = self.root / "new"
        new.write_bytes(data if isinstance(data, bytes) else line(data))
        os.replace(new, self.path)

    def test_legacy_handshake_and_repeated_subscription(self):
        subscribe = rpc("resources/subscribe", uri=URI)
        self.assertEqual(self.handle(subscribe)["error"]["code"], -32002)
        init = rpc(
            "initialize",
            protocolVersion=mcp.LEGACY,
            capabilities={},
            clientInfo={"name": "test", "version": "1"},
        )
        self.assertEqual(self.handle(init)["result"]["capabilities"], mcp.FEATURES)
        self.assertEqual(self.handle(subscribe)["error"]["code"], -32002)
        self.assertIsNone(
            self.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        self.assertEqual(self.handle(subscribe)["result"], {})
        self.publish(snapshot(11, "E2"))
        self.assertEqual(self.handle(subscribe)["result"], {})
        self.assertEqual(
            self.session.updates(),
            [
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/resources/updated",
                    "params": {"uri": URI},
                }
            ],
        )
        self.assertEqual(self.session.updates(), [])
        for _ in range(2):
            self.assertEqual(
                self.handle(rpc("resources/unsubscribe", uri=URI))["result"], {}
            )
        self.assertEqual(self.session.listeners, {})

    def test_current_observers_have_separate_cursors_and_cancellation(self):
        self.handle(listen("older"))
        self.publish(snapshot(11, "E2"))
        self.handle(listen(2))
        first = self.session.updates()
        self.assertEqual([m["params"]["_meta"][mcp.SUB_ID] for m in first], ["older"])
        self.handle(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": "older"},
            }
        )
        self.publish(snapshot(12, "E3"))
        content = self.handle(modern("resources/read", uri=URI))["result"]["contents"][
            0
        ]
        self.assertEqual(json.loads(content["text"]), snapshot(12, "E3"))
        self.assertEqual(
            self.session.updates()[0]["params"], {"uri": URI, "_meta": {mcp.SUB_ID: 2}}
        )
        self.publish(snapshot(12, "E3"))
        self.assertEqual(self.session.updates(), [])

    def test_only_fixed_resources(self):
        for req in [
            modern("resources/read", uri=URI + "?sku=hidden"),
            modern("resources/read", uri=URI, path=str(self.root / "private.db")),
            modern("resources/read", uri=URI, cap=100000),
            rpc("resources/read", uri=URI, _meta={**META, "private": "local"}),
            modern(
                "subscriptions/listen",
                notifications={"resourceSubscriptions": [URI, URI]},
            ),
            modern("tools/list"),
            modern("resources/list", cursor="private"),
            rpc("server/discover", _meta={**META, mcp.PROTOCOL: "invalid"}),
            [],
        ]:
            response = self.handle(req)
            self.assertIn("error", response)
            self.assertNotRegex(json.dumps(response), r"private|hidden|100000|/tmp")
        self.assertFalse(self.session.listeners)
        listing = self.handle(modern("resources/list"))["result"]
        self.assertEqual(listing["resources"], [mcp.RESOURCE])
        self.assertEqual(listing["ttlMs"], 0)

    def test_invalid_unpublished_snapshots_cannot_leak_or_advance_clock(self):
        self.handle(listen(2))
        initial = snapshot(11, "E2")
        initial["offers"][0]["personal"] = "PRIVATE"
        for data in (
            snapshot(11, private="PRIVATE"),
            initial,
            snapshot(11, store="other"),
            snapshot(11, channel="web"),
            snapshot(9),
            snapshot(10, "E2"),
            snapshot(50),
            b'{"store":"PRIVATE","store":"Shop"}',
            b"[" * 2000,
            b"SQLite format 3\0",
            b"x" * (mcp.board.LIMIT + 1),
        ):
            self.publish(data)
            self.assertEqual(self.session.updates(), [])
            failed = self.handle(modern("resources/read", uri=URI))
            self.assertEqual(failed["error"]["code"], -32603)
            self.assertNotRegex(json.dumps(failed), r"PRIVATE|/tmp|public-offers")
        self.publish(snapshot(11, "E2"))
        self.assertEqual(len(self.session.updates()), 1)

    def test_bad_files_are_not_reparsed_each_tick_and_transient_errors_retry(self):
        self.handle(listen(1))
        self.publish(snapshot(11, private=True))
        with patch.object(mcp, "load", wraps=mcp.load) as load:
            for _ in range(10):
                self.assertEqual(self.session.updates(), [])
            self.assertEqual(load.call_count, 1)
        self.publish(snapshot(11, "E2"))
        with patch.object(mcp, "load", side_effect=OSError):
            self.assertEqual(self.session.updates(), [])
        self.assertEqual(len(self.session.updates()), 1)

    def test_missing_symlink_and_fifo(self):
        self.handle(listen(2))
        other = self.root / "other"
        other.write_bytes(line(snapshot(11)))
        self.path.unlink()
        self.assertEqual(self.session.updates(), [])
        self.path.symlink_to(other)
        self.assertEqual(self.session.updates(), [])
        with self.assertRaises(ValueError):
            self.session.read()
        self.path.unlink()
        os.mkfifo(self.path)
        self.assertEqual(self.session.updates(), [])
        with self.assertRaises(ValueError):
            self.session.read()
        self.publish(snapshot(11))
        self.assertEqual(len(self.session.updates()), 1)

    def test_one_current_id_per_listener_and_bounded_state(self):
        for i in range(16):
            self.assertIn("method", self.handle(listen(i)))
        for i in (1, 16):
            self.assertIn("error", self.handle(listen(i)))
        self.assertEqual(len(self.session.listeners), 16)

    def command(self):
        app = self.root / "isolated.pyz"
        with zipfile.ZipFile(app, "w") as z:
            z.writestr("tools/__init__.py", "")
            for item in (mcp, mcp.board):
                z.write(item.__file__, "tools/" + Path(item.__file__).name)
            z.writestr(
                "__main__.py",
                "import sys\nfrom tools.offerwatch_catch_origin_mcp import main\nmain(sys.argv[1])\n",
            )
        return [sys.executable, "-I", "-B", "-S", str(app), str(self.path)]

    def test_idle_subscription_during_partial_line_in_zipapp(self):
        with subprocess.Popen(
            self.command(),
            cwd=self.root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as proc:
            try:

                def receive():
                    self.assertTrue(select([proc.stdout], [], [], 4)[0])
                    return json.loads(proc.stdout.readline())

                proc.stdin.write(line(listen(4)) + b"{")
                self.assertEqual(
                    receive()["method"], "notifications/subscriptions/acknowledged"
                )
                self.publish(snapshot(11, "E2"))
                self.assertEqual(receive()["method"], "notifications/resources/updated")
                proc.stdin.write(
                    b'\n{"id":1,"id":2}\n' + line(modern("resources/read", uri=URI))
                )
                for _ in range(2):
                    self.assertEqual(receive()["error"]["code"], -32700)
                self.assertEqual(
                    json.loads(receive()["result"]["contents"][0]["text"]),
                    snapshot(11, "E2"),
                )
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=4), 0)
                self.assertEqual(proc.stderr.read(), b"")
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_line_limit_and_startup_diagnostics(self):
        command = self.command()
        result = subprocess.run(
            command,
            input=b"x" * mcp.LINE_LIMIT,
            capture_output=True,
            check=True,
            timeout=4,
        )
        self.assertEqual(json.loads(result.stdout)["error"]["code"], -32700)
        self.path.write_bytes(b"PRIVATE")
        result = subprocess.run(
            command, input=b"", capture_output=True, check=False, timeout=4
        )
        self.assertEqual(
            (result.returncode, result.stderr, result.stdout), (2, b"hold\n", b"")
        )
