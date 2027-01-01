"""MCP process boundaries, strict fixture agreement and actual withdrawal."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock

from optional import catch_signal_bridge as demo


class Handoff(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.node = demo.helper()
        app, self.lab, _ = self.node.sources()
        self.app = self.root / self.node.APP
        self.app.write_bytes(app)
        self.file = self.root / "public"
        self.file.write_bytes(demo.fixture(1))

    def session(self):
        return demo.session(self.lab, self.app, self.file)

    def test_real_subscriptions_restart_and_cancellation(self):
        with self.session() as first:
            initial = first.snapshot(1)
            self.assertEqual(first.acknowledged, 1)
            self.assertEqual(first.updates, 0)
        with self.session() as second:
            self.assertEqual(second.snapshot(1, initial), initial)
            fresh = self.root / "new"
            fresh.write_bytes(demo.fixture(3))
            fresh.replace(self.file)
            second.updated()
            self.assertEqual(second.updates, 1)
            self.assertEqual(second.snapshot(3, initial), demo.fixture(3))
            second.stop()
            # Barrier. No update can race ahead of this read after cancellation.
            second.request("server/discover")
            second.start()
            self.assertEqual(second.acknowledged, 2)
            self.assertEqual(second.snapshot(3, initial), demo.fixture(3))

    def test_only_public_resource_pair(self):
        with self.session() as stream:
            entries = stream.request("resources/list")["resources"]
            self.assertEqual(len(entries), 2)
            self.assertEqual({x["uri"]: x["mimeType"] for x in entries}, demo.MIME)
            for method, args, code in (
                ("tools/list", {}, -32601),
                ("resources/read", {"uri": "offerwatch://local/consent"}, -32602),
                ("resources/read", {"uri": "offerwatch://local/trust.json"}, -32602),
                ("resources/read", {"uri": demo.HISTORY, "extra": 1}, -32602),
            ):
                with self.subTest(method=method, args=args):
                    stream.send(method, **args)
                    response = stream.receive()
                    self.assertEqual(response["id"], stream.serial)
                    self.assertEqual(response["error"]["code"], code)
                    self.assertNotIn("result", response)

    def test_changed_prefix_and_bad_suffix_not_updates(self):
        valid = self.file.read_bytes()
        changed = valid.replace(b"99000", b"99001")
        with self.session() as stream:
            self.assertEqual(stream.snapshot(1), valid)
            for bad in (changed, valid + b"{}\n", valid[:-1], b""):
                with self.subTest(data=bad):
                    self.file.write_bytes(bad)
                    for uri in demo.MIME:
                        stream.send("resources/read", uri=uri)
                        failure = stream.receive()
                        self.assertEqual(failure["id"], stream.serial)
                        self.assertEqual(failure["error"]["code"], -32603)
                    self.assertIsNone(stream.io.next(demo.time.monotonic() + 0.1))
            self.file.write_bytes(demo.fixture(3))
            stream.updated()
            self.assertEqual(stream.snapshot(3, valid), demo.fixture(3))
        # A restarted server can parse a replacement with a valid structure.
        # Our device must remember the prior bytes independently.
        self.file.write_bytes(changed)
        with self.session() as restarted:
            self.assertEqual(restarted.read(demo.HISTORY), changed)
            with self.assertRaises(ValueError):
                restarted.snapshot(1, valid)

    def test_receipt_filter_and_subscription_id(self):
        key = demo.PREFIX + "subscriptionId"
        meta = {"_meta": {key: 2}}
        proper = {
            "jsonrpc": "2.0",
            "method": "notifications/subscriptions/acknowledged",
            "params": {**meta, "notifications": demo.FILTER},
        }
        hello = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "resultType": "complete",
                "supportedVersions": [demo.VERSION],
                "capabilities": {"resources": {"subscribe": True}},
            },
        }
        cases = (
            None,
            proper | {"id": 2},
            proper | {"jsonrpc": "1.0"},
            proper | {"method": "notifications/resources/updated"},
            proper | {"params": {"notifications": demo.FILTER}},
            proper | {"params": {"_meta": {key: 1}, "notifications": demo.FILTER}},
            proper
            | {
                "params": {
                    **meta,
                    "notifications": {"resourceSubscriptions": [demo.HISTORY]},
                }
            },
        )
        for bad in cases:
            with self.subTest(packet=bad):
                channel = Mock()
                channel.next.side_effect = [hello, bad]
                client = demo.Subscription(channel)
                with self.assertRaises(ValueError):
                    client.start()
                self.assertEqual(client.acknowledged, 0)
        channel = Mock()
        event = {
            "jsonrpc": "2.0",
            "method": "notifications/resources/updated",
            "params": {**meta, "uri": demo.LATEST},
        }
        channel.next.side_effect = [
            hello,
            proper,
            event | {"params": {"_meta": {key: True}, "uri": demo.LATEST}},
            event | {"params": {**meta, "uri": demo.HISTORY}},
            event | {"params": {**meta, "uri": demo.LATEST, "consent": True}},
            event,
        ]
        client = demo.Subscription(channel)
        client.start()
        for _ in range(3):
            with self.assertRaises(ValueError):
                client.updated()
        self.assertEqual(client.updates, 0)
        client.updated()
        self.assertEqual(client.updates, 1)

    def test_mixed_generation_and_changed_prefix(self):
        initial, final = demo.fixture(1), demo.fixture(3)
        old = demo.canonical(demo.metadata(initial, 1))
        meta = demo.metadata(final, 3)
        good = demo.canonical(meta)
        for earlier, first, raw, last in (
            (initial, old, final, good),
            (initial, good, final, old),
            (initial, old, final, old),
            (initial, good, final[:-1], good),
            (initial.replace(b"99000", b"99001"), good, final, good),
            (initial, good, initial, good),
            (initial, good + b" ", final, good + b" "),
            (initial, good, final + b"\n", good),
            *(
                (
                    initial,
                    demo.canonical(meta | delta),
                    final,
                    demo.canonical(meta | delta),
                )
                for delta in (
                    {"series": "Other"},
                    {"end": 1700000004},
                    {"lines": True},
                    {"sha256": "a" * 64},
                    {"bytes": len(final) + 1},
                    {"consent": True},
                )
            ),
        ):
            client = demo.Subscription(Mock())
            client.read = Mock(side_effect=[first, raw, last])
            with (
                self.subTest(data=first, previous=earlier),
                self.assertRaises(ValueError),
            ):
                client.snapshot(3, earlier)

    def test_recovery_does_not_override_a_withdrawn_watch(self):
        wake = self.lab.wake
        for revoke, expected in ((True, "withdrawn"), (False, "fetch")):
            path = self.root / f"{revoke}.db"
            demo.enroll(wake, path, demo.fixture(1))
            if revoke:
                self.assertEqual(
                    wake.device.handle(path, ["withdraw"])["status"], "withdrawn"
                )
            self.assertEqual(demo.consume(wake, path, demo.fixture(3), 3), expected)
            repeated = demo.consume(wake, path, demo.fixture(3), 3)
            self.assertEqual(repeated, "withdrawn" if revoke else "claimed")

    def unpack(self):
        for name in (
            "catch_signal_node.py",
            "catch_signal_bridge.py",
            "catch_signal_lab.py",
            self.node.JS,
        ):
            shutil.copyfile(demo.HERE / name, self.root / name)

    def isolated(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-S", "catch_signal_bridge.py", *args],
            cwd=self.root,
            capture_output=True,
            timeout=24,
            check=False,
        )

    def test_explicit_arguments_and_changed_sync_rejected(self):
        self.unpack()
        first = self.isolated("https://store.example")
        self.app.write_bytes(self.app.read_bytes() + b"x")
        for p in first, self.isolated():
            self.assertEqual((p.returncode, p.stdout, p.stderr), (2, b"", b"hold\n"))

    @skipUnless(
        os.environ.get("CATCH_STORE_SCALE") == "1"
        and shutil.which("node")
        and shutil.which("openssl"),
        "opt-in temporary loopback demo",
    )
    def test_unpacked_node_to_mcp(self):
        self.unpack()
        p = self.isolated()
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(
            json.loads(p.stdout),
            {
                "status": "checked",
                "synthetic": True,
                "protocol": "2026-07-28",
                "lines": [1, 1, 3, 3],
                "added": 2,
                "subscriptions": 2,
                "updates": 1,
                "sync": 2,
                "totals": [99000, 102000, 99000],
                "sha256": "93029f09d182a350b411181ccdc0aa2f1d53d5f745f73b7e8042cf269d83581c",
                "withdrawal": "withdrawn",
                "displayed": False,
                "checkouts": 0,
            },
        )
