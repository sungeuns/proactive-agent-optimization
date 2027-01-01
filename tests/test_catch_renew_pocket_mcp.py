"""No network, SDK installation or live subscriptions needed."""

import io
import json
import sqlite3
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from optional.catch_renew_pocket_mcp import seed
from tools import offerwatch_renew_pocket as pocket
from tools import offerwatch_renew_pocket_mcp as adapter

ENTRY = Path(adapter.__file__).resolve()
MOCK_PATH = Path("/private/host.db")
META = {adapter.PROTOCOL: "2026-07-28", adapter.CAPS: {}}
QUERY = {"name": "offerwatch_inbox", "arguments": {}}
READY = {
    "status": "ready",
    "currency": "KRW",
    "sku": "WX-101",
    "total": 99000,
    "revision": 4,
    "until": 1950000000000,
}
EMPTY = {"status": "empty"}


def msg(method="tools/call", params=None, *, modern=True):
    params = QUERY if params is None else params
    return {
        "jsonrpc": "2.0",
        "method": method,
        "id": 11,
        "params": {**params, "_meta": META} if modern else params,
    }


def frame(data):
    return json.dumps(data).encode() + b"\n"


class Protocol(unittest.TestCase):
    def setUp(self):
        self.session = adapter.Session(MOCK_PATH)

    def test_handshakes_and_discovery_dont_read(self):
        with patch.object(adapter, "_read") as probe:
            self.assertIn("error", self.session.handle(msg(modern=False)))
            modern = self.session.handle(msg("server/discover", {}))["result"]
            self.assertEqual(modern["capabilities"], {"tools": {}})
            init = msg(
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1.0"},
                },
                modern=False,
            )
            legacy = self.session.handle(init)["result"]
            self.assertEqual(legacy["protocolVersion"], "2025-11-25")
            self.assertIn("error", self.session.handle(msg(modern=False)))
            self.assertIsNone(
                self.session.handle(
                    {"jsonrpc": "2.0", "method": "notifications/initialized"}
                )
            )
            for mode in (False, True):
                listing = self.session.handle(msg("tools/list", {}, modern=mode))[
                    "result"
                ]
                self.assertEqual(len(listing["tools"]), 1)
                tool = listing["tools"][0]
                self.assertEqual(tool["name"], "offerwatch_inbox")
                self.assertTrue(tool["annotations"]["readOnlyHint"])
                self.assertFalse(tool["inputSchema"]["additionalProperties"])
                self.assertEqual(tool["inputSchema"]["properties"], {})
                self.assertNotIn(str(MOCK_PATH), json.dumps(listing))
            probe.assert_not_called()
            probe.return_value = EMPTY
            self.assertEqual(
                self.session.handle(msg(modern=False))["result"]["structuredContent"],
                EMPTY,
            )

    def test_bad_args_version_path_and_notifications_never_read(self):
        with patch.object(adapter, "_read") as probe:
            bad = [
                msg("tools/list", {"path": "other"}),
                msg("resources/read", {}),
                msg(params={"name": "take"}),
                msg(params=QUERY | {"path": "elsewhere"}),
                msg(params={}),
                msg() | {"id": True},
            ]
            for value in (
                None,
                [],
                False,
                {"budget": 1},
                {"zone": "63122"},
                {"path": "/other.db"},
                {"take": True},
            ):
                bad.append(msg(params=QUERY | {"arguments": value}))
            for meta in (
                None,
                {},
                META | {"private": 1},
                META | {adapter.PROTOCOL: "2099-01-01"},
            ):
                bad.append(msg(params=QUERY | {"_meta": meta}, modern=False))
            for data in bad:
                with self.subTest(data=data):
                    self.assertIn("error", self.session.handle(data))
            note = msg()
            del note["id"]
            self.assertIsNone(self.session.handle(note))
            for args in ([], ["private.db"], ["/a/../b"], ["/a", "/b"], ["/a\x00b"]):
                self.assertEqual(adapter.main(args), 2)
            probe.assert_not_called()

    def test_discard_private_or_invalid_results_and_fail_closed(self):
        bad = [
            EMPTY | {"ticket": "secret"},
            READY | {"zone": "secret"},
            READY | {"revision": True},
            READY | {"sku": "bad\n"},
            READY | {"total": 0},
            READY | {"currency": "USD"},
            READY | {"until": 2**53},
            None,
            ValueError("secret"),
            sqlite3.DatabaseError("secret"),
        ]
        with patch.object(adapter, "_read", side_effect=bad):
            for _ in bad:
                result = self.session.handle(msg())["result"]
                self.assertIs(result["isError"], True)
                self.assertNotIn("structuredContent", result)
                self.assertNotIn("secret", json.dumps(result))

    def test_expiry_is_exclusive_and_each_call_reopens(self):
        end = READY["until"] * 1_000_000
        with (
            patch.object(
                adapter, "_read", side_effect=[READY, READY, READY, EMPTY]
            ) as probe,
            patch.object(adapter.time, "time_ns", side_effect=[end - 1, end, end + 1]),
        ):
            for expected in (READY, EMPTY, EMPTY, EMPTY):
                result = self.session.handle(msg(params={"name": "offerwatch_inbox"}))[
                    "result"
                ]
                self.assertEqual(result["structuredContent"], expected)
                self.assertEqual(json.loads(result["content"][0]["text"]), expected)
            self.assertEqual(probe.call_args_list, [call(MOCK_PATH)] * 4)

    def test_transport_rejects_ambiguous_frames_before_dispatch(self):
        valid = frame(msg())
        with patch.object(adapter, "_read") as probe:
            for raw in (
                b"\xff\n",
                valid[:-1],
                valid.replace(b'"id": 11', b'"id": 0, "id": 11'),
                valid.replace(b'"id": 11', b'"id": NaN'),
                b" " * adapter.MAX_LINE + valid,
            ):
                out = io.BytesIO()
                adapter.serve(self.session, io.BytesIO(raw), out)
                self.assertEqual(json.loads(out.getvalue())["error"]["code"], -32700)
            probe.assert_not_called()


class Integration(unittest.TestCase):
    def request(self, path, entry=ENTRY):
        data = frame(msg("tools/list", {})) + frame(msg()) + frame(msg())
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", entry, path],
            input=data,
            capture_output=True,
            timeout=6,
            check=True,
            cwd=path.parent,
        )
        self.assertEqual(result.stderr, b"")
        for secret in (
            b'"63122"',
            b'"budget"',
            b'"zone"',
            b"shop-kr",
            b"private.db",
            b"ticket",
            str(path.parent).encode(),
        ):
            self.assertNotIn(secret, result.stdout)
        listing, a, b = [json.loads(x)["result"] for x in result.stdout.splitlines()]
        self.assertEqual(len(listing["tools"]), 1)
        self.assertEqual(a, b)
        return a

    def test_mid_read_expiry_and_same_session_revocation(self):
        with TemporaryDirectory() as home:
            path = Path(home).resolve() / "private.db"
            expected = seed(path)
            session = adapter.Session(path)

            def read():
                return session.handle(msg())["result"]["structuredContent"]

            self.assertEqual(read(), expected)
            with (
                patch.object(pocket, "now", return_value=expected["until"] - 1),
                patch.object(
                    adapter.time, "time_ns", return_value=expected["until"] * 1_000_000
                ),
            ):
                self.assertEqual(pocket.inbox(path), expected)
                self.assertEqual(read(), EMPTY)
            pocket.revoke(path)
            self.assertEqual(read(), EMPTY)

    def test_host_permissions_are_checked_on_each_read(self):
        with TemporaryDirectory() as home:
            path = Path(home).resolve() / "private.db"
            expected = seed(path)
            session = adapter.Session(path)
            self.assertEqual(
                session.handle(msg())["result"]["structuredContent"], expected
            )
            path.chmod(0o640)
            self.assertTrue(session.handle(msg())["result"]["isError"])
            path.chmod(0o600)
            self.assertEqual(
                session.handle(msg())["result"]["structuredContent"], expected
            )

    def test_source_repeat_non_consuming_take_and_revoke(self):
        for action in (pocket.take, pocket.revoke):
            with TemporaryDirectory() as home:
                path = Path(home).resolve() / "private.db"
                expected = seed(path)
                content, stamp = path.read_bytes(), path.stat().st_mtime_ns
                self.assertEqual(self.request(path)["structuredContent"], expected)
                self.assertEqual(path.read_bytes(), content)
                self.assertEqual(path.stat().st_mtime_ns, stamp)
                self.assertEqual(list(path.parent.iterdir()), [path])
                self.assertEqual(pocket.inbox(path), expected)
                action(path)
                self.assertEqual(self.request(path)["structuredContent"], EMPTY)

    def test_absent_and_corrupt_db_yield_error_without_creation(self):
        with TemporaryDirectory() as home:
            path = Path(home).resolve() / "private.db"
            self.assertTrue(self.request(path)["isError"])
            self.assertFalse(path.exists())
            path.write_bytes(b"corrupt")
            path.chmod(0o600)
            self.assertTrue(self.request(path)["isError"])
            self.assertEqual(path.read_bytes(), b"corrupt")

    def test_isolated_zipapp_with_path_argument(self):
        with TemporaryDirectory() as home:
            path = Path(home).resolve() / "private.db"
            expected = seed(path)
            archive = path.with_name("test.pyz")
            with zipfile.ZipFile(archive, "x") as z:
                z.writestr("tools/__init__.py", "")
                z.writestr(
                    "__main__.py",
                    "from tools.offerwatch_renew_pocket_mcp import main\nfrom pathlib import Path\nimport sys\nraise SystemExit(main([Path(sys.argv[1])]))",
                )
                for name in ("landed", "postage", "pocket", "pocket_mcp"):
                    src = ENTRY.with_name("offerwatch_renew_" + name + ".py")
                    z.write(src, "tools/" + src.name)
            self.assertEqual(self.request(path, archive)["structuredContent"], expected)
