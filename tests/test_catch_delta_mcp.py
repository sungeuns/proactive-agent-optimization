"""Read-only protocol and restart checks without an external SDK."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_delta as delta
from tools import offerwatch_catch_delta_mcp as mcp
from tools import offerwatch_catch_origin_mcp as wire

META = {wire.PROTOCOL: wire.CURRENT, wire.CAPS: {}}
HEAD = mcp.HEAD
UPDATES = mcp.UPDATES


def request(method, key=1, **params):
    return {"jsonrpc": "2.0", "method": method, "id": key, "params": params}


def modern(method, key=1, **params):
    return request(method, key, _meta=META, **params)


def listen(key=100, uri=HEAD):
    return modern(
        "subscriptions/listen", key, notifications={"resourceSubscriptions": [uri]}
    )


def board(at=100, withdraw=(), changed=(), count=100, store="shop1"):
    return {
        "version": 1,
        "store": store,
        "at": at,
        "currency": "KRW",
        "channel": "mobile",
        "offers": [
            {
                "sku": f"S{i:04d}",
                "price": 99000,
                "active": True,
                "episode": f"New{i}" if i in changed else f"E{i}",
                "start": 1,
                "end": 10000,
            }
            for i in range(1, count + 1)
            if i not in withdraw
        ],
    }


class LocalUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "public.db"
        self.first = board()
        self.token = delta.publish(self.path, self.first)
        self.session = mcp.Session(self.path)

    def read(self, uri):
        msg = self.session.handle(modern("resources/read", uri=uri))
        self.assertNotIn(str(self.root), json.dumps(msg))
        result = msg["result"]
        self.assertEqual(result["ttlMs"], 0)
        self.assertEqual(result["_meta"][wire.PREFIX + "serverInfo"], mcp.SERVER)
        (content,) = result["contents"]
        self.assertEqual(
            (content["uri"], content["mimeType"]), (uri, "application/json")
        )
        return json.loads(content["text"])

    def test_discovery(self):
        def ask(method):
            return self.session.handle(modern(method))["result"]

        self.assertEqual(ask("resources/list")["resources"], mcp.RESOURCES)
        self.assertEqual(
            ask("resources/templates/list")["resourceTemplates"], [mcp.TEMPLATE]
        )
        self.assertEqual(ask("server/discover")["capabilities"], wire.FEATURES)
        self.assertEqual(self.read(HEAD), delta.head(self.path))
        self.assertEqual(delta.restore(None, self.read(UPDATES)), self.first)
        self.assertEqual(self.read(UPDATES + "/" + "0" * 64), self.read(UPDATES))
        same = self.read(UPDATES + "/" + self.token)
        self.assertEqual(same["kind"], "same")
        self.assertEqual(delta.restore(self.first, same), self.first)

    def test_single_signal_recovers_several_publications_and_withdrawal(self):
        self.assertEqual(
            self.session.handle(listen("a"))["params"]["notifications"],
            {"resourceSubscriptions": [HEAD]},
        )
        delta.publish(self.path, board(101, changed=(6,)))
        delta.publish(self.path, board(102, changed=(6,), withdraw=(2,)))
        latest = board(103, changed=(6, 11), withdraw=(2,))
        token = delta.publish(self.path, latest)
        packet = self.read(UPDATES + "/" + self.token)
        self.assertEqual(packet["kind"], "delta")
        self.assertEqual(packet["remove"], ["S0002"])
        self.assertEqual([r["sku"] for r in packet["upsert"]], ["S0006", "S0011"])
        self.assertEqual(delta.restore(self.first, packet), latest)
        self.assertEqual(self.read(HEAD)["token"], token)
        self.assertEqual(
            self.session.updates(),
            [wire.notice("notifications/resources/updated", "a", uri=HEAD)],
        )
        self.assertEqual(delta.publish(self.path, latest), token)
        self.assertEqual(self.session.updates(), [])

    def test_disconnect_and_expired_history(self):
        self.session.handle(listen())
        self.session.handle(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": 100},
            }
        )
        delta.publish(self.path, board(101, changed=(10,)), keep=2)
        self.assertEqual(self.session.updates(), [])
        latest = board(102, changed=(10, 26))
        delta.publish(self.path, latest, keep=2)
        self.session = mcp.Session(self.path)
        pkt = self.read(UPDATES + "/" + self.token)
        self.assertEqual(pkt["kind"], "full")
        self.assertEqual(delta.restore(self.first, pkt), latest)
        self.assertEqual(self.read(UPDATES + "/" + pkt["token"])["kind"], "same")

    def test_stale_database_rollback_or_wrong_store_never_escapes(self):
        self.session.handle(listen())
        for replacement in [
            board(99),
            board(100, changed=(3,)),
            board(101, store="private"),
        ]:
            temp = self.root / "temp.db"
            delta.publish(temp, replacement)
            temp.replace(self.path)
            self.assertEqual(self.session.updates(), [])
            for uri in (HEAD, UPDATES, UPDATES + "/" + self.token):
                m = self.session.handle(modern("resources/read", uri=uri))
                self.assertEqual(m["error"]["code"], -32603)
                self.assertNotRegex(json.dumps(m), "private|shop1|/tmp|public.db")
        new = self.root / "next.db"
        delta.publish(new, board(110))
        new.replace(self.path)
        self.assertEqual(len(self.session.updates()), 1)
        self.assertEqual(self.read(HEAD)["at"], 110)

    def test_invalid_uri_cannot_name_a_file_or_pass_buyer_fields(self):
        invalid = [
            modern("resources/read", uri=s)
            for s in (
                "",
                wire.URI,
                UPDATES + "/",
                UPDATES + "/" + "A" * 64,
                UPDATES + "/" + "a" * 65,
                HEAD + "?sku=secret",
                UPDATES + "/../secret",
                UPDATES + "/%2e%2e",
                UPDATES + "/" + self.token + "?price=99000",
                str(self.path),
            )
        ]
        invalid.extend(
            [
                listen(uri=wire.URI),
                listen(uri=UPDATES),
                listen(uri=UPDATES + "/" + self.token),
                modern("resources/read", uri=HEAD, limit=99000),
                modern("resources/read", uri=HEAD, target="secret"),
                modern("resources/read", uri=82),
                modern("tools/list"),
                modern("resources/list", cursor="secret"),
                modern("resources/read", uri=UPDATES, path="secret"),
                [],
                None,
            ]
        )
        with (
            patch.object(delta, "head") as read,
            patch.object(delta, "answer") as answer,
        ):
            for req in invalid:
                reply = self.session.handle(req)
                self.assertIn("error", reply)
                self.assertNotRegex(json.dumps(reply), "secret|99000|public.db")
            read.assert_not_called()
            answer.assert_not_called()
        self.assertFalse(self.session.listeners)

    def test_legacy_head_only_with_duplicates(self):
        h = self.session.handle
        subscribe = request("resources/subscribe", uri=HEAD)
        self.assertIn("error", h(subscribe))
        init = h(
            request(
                "initialize",
                protocolVersion=wire.LEGACY,
                capabilities={},
                clientInfo={"name": "reader", "version": "1"},
            )
        )
        self.assertEqual(init["result"]["serverInfo"], mcp.SERVER)
        h({"jsonrpc": "2.0", "method": "notifications/initialized"})
        for uri in (UPDATES, UPDATES + "/" + self.token, wire.URI):
            self.assertIn("error", h(request("resources/subscribe", uri=uri)))
        self.assertEqual(h(subscribe)["result"], {})
        delta.publish(self.path, board(101))
        self.assertEqual(h(subscribe)["result"], {})
        self.assertEqual(
            self.session.updates(),
            [wire.notice("notifications/resources/updated", None, uri=HEAD)],
        )
        h(request("resources/unsubscribe", uri=HEAD))
        self.assertFalse(self.session.listeners)

    def test_idle_polls_do_not_consume_full_reads_or_miss_an_inflight_change(self):
        self.session.handle(listen())
        with (
            patch.object(mcp, "monotonic", return_value=10) as clock,
            patch.object(delta, "head", wraps=delta.head) as read,
        ):
            for _ in range(20):
                self.assertEqual(self.session.updates(), [])
            self.assertEqual(read.call_count, 1)
            clock.return_value = 12
            self.assertEqual(self.session.updates(), [])
            self.assertEqual(read.call_count, 2)
            delta.publish(self.path, board(101, changed=(4,)))
            self.assertEqual(len(self.session.updates()), 1)
            self.assertEqual(read.call_count, 3)
            self.read(HEAD)
            self.assertEqual(read.call_count, 4)

    def test_wal_commits_are_read_even_when_main_file_has_not_changed(self):
        self.session.handle(listen())
        self.assertEqual(self.session.updates(), [])
        db = sqlite3.connect(self.path)
        try:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            db.execute("BEGIN")
            db.execute("SELECT count(*) FROM revisions").fetchone()
            before = wire.signature(self.path.lstat())
            for at in [101, 102]:
                delta.publish(self.path, board(at, changed=(4,)))
                self.assertTrue(Path(str(self.path) + "-wal").exists())
                self.assertEqual(wire.signature(self.path.lstat()), before)
                self.assertEqual(len(self.session.updates()), 1)
                self.assertEqual(self.read(HEAD)["at"], at)
        finally:
            db.close()

    def test_unreadable_database_does_not_leak_raw_data_or_paths(self):
        self.session.handle(listen())
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE revisions SET body=?", (b"not-public",))
        db.close()
        self.assertEqual(self.session.updates(), [])
        for uri in (HEAD, UPDATES, UPDATES + "/" + self.token):
            self.assertEqual(
                self.session.handle(modern("resources/read", uri=uri)),
                wire.error(1, -32603, "Public board unavailable"),
            )
        link = self.root / "link.db"
        link.symlink_to(self.path)
        for f in [self.path, link, self.root / "missing.db"]:
            proc = subprocess.run(
                [sys.executable, "-B", "-S", "-m", mcp.__name__, str(f)],
                cwd=Path(__file__).resolve().parents[1],
                input=b"",
                capture_output=True,
                check=False,
                timeout=5,
            )
            self.assertEqual(
                (proc.returncode, proc.stderr, proc.stdout), (2, b"hold\n", b"")
            )

    def test_offline_batch_on_actual_stdio(self):
        requests = [
            modern("resources/read", uri=uri)
            for uri in (HEAD, UPDATES, UPDATES + "/" + self.token)
        ]
        proc = subprocess.run(
            [sys.executable, "-B", "-S", "-m", mcp.__name__, str(self.path)],
            cwd=Path(__file__).resolve().parents[1],
            input=b"".join(json.dumps(r).encode() + b"\n" for r in requests),
            capture_output=True,
            timeout=5,
            check=True,
        )
        self.assertEqual(proc.stderr, b"")
        self.assertNotIn(b"public.db", proc.stdout)
        responses = [
            json.loads(json.loads(line)["result"]["contents"][0]["text"])
            for line in proc.stdout.splitlines()
        ]
        self.assertEqual([row["token"] for row in responses], [self.token] * 3)
        self.assertEqual([row.get("kind") for row in responses], [None, "full", "same"])
