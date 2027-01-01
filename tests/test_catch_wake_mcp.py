"""Verify local legacy and current MCP subscriptions without an SDK or network."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from select import select
from unittest.mock import patch

from optional import catch_wake_mcp as evidence
from optional.catch_kit import wake_app
from tools import offerwatch_catch_wake_mcp as server

base = server.base
LATEST, JOURNAL = server.URIS
START = b'["OfferWatch-Pages-1","Store",0,100,[[100,[["BOOK",120000]]]]]\n'
NEXT = b'["OfferWatch-Pages-1","Store",100,101,[[101,[["BOOK",98000]]]]]\n'
END = b'["OfferWatch-Pages-1","Store",101,102,[]]\n'
META = {server.PROTOCOL: "2026-07-28", server.CAPS: {}}
FEATURES = {"resources": {"subscribe": True}}


def rpc(method, key=1, **args):
    return {"jsonrpc": "2.0", "id": key, "method": method, "params": args}


def modern(method, key=1, **args):
    return rpc(method, key, _meta=META, **args)


def listen(key, *uris):
    return modern(
        "subscriptions/listen", key, notifications={"resourceSubscriptions": list(uris)}
    )


def cancel(key):
    return {
        "jsonrpc": "2.0",
        "method": "notifications/cancelled",
        "params": {"requestId": key},
    }


def notice(uri, key=None):
    params = {"uri": uri}
    if key is not None:
        params["_meta"] = {"io.modelcontextprotocol/subscriptionId": key}
    return {
        "jsonrpc": "2.0",
        "method": "notifications/resources/updated",
        "params": params,
    }


def legacy():
    return [
        rpc(
            "initialize",
            protocolVersion="2025-11-25",
            clientInfo={"name": "local", "version": "1"},
            capabilities={},
        ),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]


class Wake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve() / "public.jsonl"
        self.path.write_bytes(START)
        self.s = server.Session("Store", self.path)

    def start(self):
        init, ready = legacy()
        result = self.s.handle(init)["result"]
        self.assertEqual(result["protocolVersion"], "2025-11-25")
        self.assertEqual(result["capabilities"], FEATURES)
        self.assertIsNone(self.s.handle(ready))

    def replace(self, raw):
        new = self.path.with_suffix(".next")
        new.write_bytes(raw)
        os.replace(new, self.path)

    def test_legacy_registration_and_idempotent_revocation(self):
        subscribe = rpc("resources/subscribe", uri=LATEST)
        self.assertEqual(self.s.handle(subscribe)["error"]["code"], -32002)
        self.start()
        for _ in range(2):
            self.assertEqual(self.s.handle(subscribe)["result"], {})
        self.assertEqual(self.s.updates(), [])
        self.replace(START + NEXT)
        self.s.handle(subscribe)
        self.assertEqual(self.s.updates(), [notice(LATEST)])
        for _ in range(2):
            self.assertEqual(
                self.s.handle(rpc("resources/unsubscribe", uri=LATEST))["result"], {}
            )
        self.replace(START + NEXT + END)
        self.s.handle(subscribe)
        self.assertEqual(self.s.updates(), [])

    def test_legacy_notice_cannot_acknowledge_metadata(self):
        self.start()
        self.s.handle(rpc("resources/subscribe", uri=JOURNAL))
        self.replace(START + NEXT + END)
        self.assertEqual(self.s.updates(), [notice(JOURNAL)])
        get = rpc("resources/read", uri=JOURNAL)
        self.assertEqual(self.s.handle(get)["error"]["code"], -32001)
        card = self.s.handle(rpc("resources/read", uri=LATEST))["result"]["contents"][0]
        journal = self.s.handle(get)["result"]["contents"][0]
        self.assertEqual(
            base.validate(card["text"], journal["text"], "Store")["end"], 102
        )
        self.assertEqual(self.s.updates(), [])

    def test_strict_subscription_inputs(self):
        self.start()
        for method in ("resources/subscribe", "resources/unsubscribe"):
            for params in (
                {},
                {"uri": LATEST, "sku": "BOOK"},
                {"uri": LATEST, "_meta": {"watch": 1}},
                {"uri": None},
            ):
                self.assertEqual(
                    self.s.handle(rpc(method, **params))["error"]["code"], -32602
                )
            self.assertEqual(
                self.s.handle(rpc(method, uri=LATEST + "?cap=1"))["error"]["code"],
                -32002,
            )
        for msg in (
            listen(2),
            listen(2, LATEST, LATEST),
            listen(2, "unknown"),
            listen(2, []),
            modern("subscriptions/listen", notifications={"toolsListChanged": True}),
            modern("resources/read", uri=JOURNAL, path="other"),
        ):
            self.assertEqual(self.s.handle(msg)["error"]["code"], -32602)
        self.assertFalse(self.s.subscriptions)

    def test_modern_direct_read_needs_no_initialize_or_previous_card(self):
        self.replace(START + NEXT)
        result = self.s.handle(modern("resources/read", uri=JOURNAL))["result"]
        self.assertEqual(result["contents"][0]["text"].encode(), START + NEXT)
        for method in ("server/discover", "resources/list", "resources/templates/list"):
            data = self.s.handle(modern(method))["result"]
            self.assertEqual(
                (data["resultType"], data["cacheScope"], data["ttlMs"]),
                ("complete", "private", 0),
            )
        discovery = self.s.handle(modern("server/discover"))["result"]
        self.assertEqual(discovery["supportedVersions"], ["2026-07-28", "2025-11-25"])
        self.assertEqual(discovery["capabilities"], FEATURES)
        self.assertEqual(
            self.s.handle(modern("resources/subscribe", uri=LATEST))["error"]["code"],
            -32601,
        )

    def test_modern_meta_and_unknown_version(self):
        for meta in (
            None,
            {},
            [],
            {server.PROTOCOL: server.CURRENT},
            {**META, server.CAPS: False},
            {**META, server.INFO: 10},
        ):
            self.assertEqual(
                self.s.handle(rpc("server/discover", _meta=meta))["error"]["code"],
                -32602,
            )
        err = self.s.handle(
            rpc("server/discover", _meta={**META, server.PROTOCOL: "future"})
        )["error"]
        self.assertEqual(err["code"], -32022)
        self.assertEqual(err["data"]["requested"], "future")
        self.assertIn(server.CURRENT, err["data"]["supported"])

    def test_concurrent_listens_and_cancellation(self):
        for k, uris in ((0, (LATEST, JOURNAL)), ("other", (LATEST,))):
            self.assertEqual(
                self.s.handle(listen(k, *uris)),
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/subscriptions/acknowledged",
                    "params": {
                        "_meta": {server.SUB_ID: k},
                        "notifications": {"resourceSubscriptions": list(uris)},
                    },
                },
            )
        self.assertEqual(self.s.handle(listen(0, LATEST))["error"]["code"], -32602)
        self.s.handle(cancel(False))
        self.replace(START + NEXT)
        self.assertEqual(
            self.s.updates(),
            [notice(LATEST, 0), notice(LATEST, "other"), notice(JOURNAL, 0)],
        )
        self.assertIsNone(self.s.handle(cancel(0)))
        self.replace(START + NEXT + END)
        self.assertEqual(self.s.updates(), [notice(LATEST, "other")])
        self.assertIsNone(self.s.handle(cancel("other")))
        self.assertFalse(self.s.subscriptions)

    def test_limit_and_restart(self):
        for i in range(16):
            self.assertEqual(self.s.handle(listen(i, JOURNAL))["method"], server.ACK)
        self.assertIn("error", self.s.handle(listen(16, LATEST)))
        self.s.handle(cancel(8))
        self.assertEqual(self.s.handle(listen(16, LATEST))["method"], server.ACK)
        fresh = server.Session("Store", self.path)
        self.replace(START + NEXT)
        self.assertEqual(fresh.updates(), [])
        fresh.handle(listen(1, LATEST))
        self.assertEqual(fresh.updates(), [])
        self.replace(START + NEXT + END)
        self.assertEqual(fresh.updates(), [notice(LATEST, 1)])

    def test_unchanged_file_is_not_reparsed_and_incomplete_version_is_quiet(self):
        self.s.handle(listen(1, LATEST))
        self.assertEqual(self.s.updates(), [])
        with patch.object(base, "load", side_effect=AssertionError("unchanged")):
            for _ in range(20):
                self.assertEqual(self.s.updates(), [])
        for raw in (
            START,
            START + NEXT[:-1],
            START.replace(b"120000", b"120001"),
            START + END,
            b"",
        ):
            self.replace(raw)
            self.assertEqual(self.s.updates(), [])
        self.path.unlink()
        self.assertEqual(self.s.updates(), [])
        self.replace(START + NEXT)
        with patch.object(base, "load", side_effect=OSError):
            self.assertEqual(self.s.updates(), [])
        self.assertEqual(self.s.updates(), [notice(LATEST, 1)])
        self.replace(START)
        self.assertEqual(self.s.updates(), [])
        self.assertEqual(
            self.s.handle(modern("resources/read", uri=JOURNAL))["error"]["code"],
            -32603,
        )
        self.replace(START + NEXT + END)
        self.assertEqual(self.s.updates(), [notice(LATEST, 1)])

    def test_read_between_ticks_does_not_lose_notice(self):
        self.s.handle(listen("a", LATEST))
        self.replace(START + NEXT)
        self.s.handle(modern("resources/read", uri=LATEST))
        self.s.handle(listen("b", JOURNAL))
        self.assertEqual(self.s.updates(), [notice(LATEST, "a")])

    def test_real_pyz_partial_request_does_not_block_idle_listener(self):
        app = self.path.with_name("OfferWatch-Wake.pyz")
        app.write_bytes(wake_app())
        cmd = [sys.executable, "-I", "-B", "-S", app, "mcp", "Store", self.path]
        with subprocess.Popen(
            cmd,
            env={},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as proc:

            def read():
                self.assertTrue(select([proc.stdout], [], [], 3)[0])
                return json.loads(proc.stdout.readline())

            try:
                proc.stdin.write(base.encode(listen(4, LATEST)) + b'\n{"jsonrpc":')
                self.assertEqual(read()["method"], server.ACK)
                self.replace(START + NEXT)
                self.assertEqual(read(), notice(LATEST, 4))
                proc.stdin.write(
                    b'"2.0","method":"notifications/cancelled","params":{"requestId":4}}\n'
                    + base.encode(modern("resources/list", 2))
                    + b"\n"
                )
                self.assertEqual(read()["id"], 2)
                self.replace(START + NEXT + END)
                self.assertFalse(select([proc.stdout], [], [], 0.25)[0])
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=3), 0)
                self.assertEqual(proc.stderr.read(), b"")
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_bad_framing_and_eof(self):
        for raw in (
            b'{"id":1,"id":2}\n',
            b"\xff\n",
            b"{" * base.LINE_LIMIT + b"\n",
            b'{"id":',
        ):
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tools.offerwatch_catch_wake_mcp",
                    "Store",
                    self.path,
                ],
                env={},
                cwd=Path(__file__).resolve().parents[1],
                input=raw,
                capture_output=True,
                timeout=4,
                check=True,
            )
            self.assertEqual(json.loads(result.stdout)["error"]["code"], -32700)
            self.assertFalse(result.stderr)

    def test_saved_measurement(self):
        results = evidence.read()
        self.assertEqual([row["notices"] for row in results["clients"]], [6, 6])
