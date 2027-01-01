"""Check opt-in, missed revisions, SQLite recovery and private deadlines on disk."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_lotkeep as lab
from optional import catch_renew_lotkeep_kit as kit
from tools import offerwatch_renew_lotkeep as k
from tools import offerwatch_renew_lotkeep_mcp as mcp
from tools.offerwatch_renew_lotsync_client import PARAM


def start(sample):
    state = k.create(kit.SCOPE)
    return [k.publish(state, row) for row in sample]


def reader(wire=None, *, now=None, cancel=()):
    if now is None:
        now = wire["current"]["observed"]
    return {"now": now, "packet": wire, "cancel": list(cancel)}


class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = kit.sample()["rows"]
        cls.a, cls.b, cls.c, cls.d = start(cls.rows)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.db = self.folder / "개인.db"
        self.seller = self.folder / "판매.db"
        k.init(self.db, kit.SCOPE, kit.CONFIG)
        k.init(self.seller, kit.SCOPE)

    def act(self, *args, **kwargs):
        return k.apply(self.db, "reader", reader(*args, **kwargs))

    def test_restart(self):
        self.assertEqual(self.act(self.a)["inbox"], {})
        result = self.act(self.c)
        self.assertEqual(result["changed"], ["one"])
        self.assertEqual(result["inbox"]["one"]["entry"], 3)
        self.assertEqual(result["inbox"]["one"]["total"], 292000)
        repeat = self.act(self.c)
        self.assertFalse(repeat["changed"])
        self.assertEqual(repeat["inbox"], result["inbox"])
        self.assertEqual(self.act(self.d)["withdrawn"], ["one"])

    def test_first_registration(self):
        self.assertEqual(self.act(self.c)["inbox"], {})
        self.assertEqual(self.act(self.d)["withdrawn"], [])

    def test_ignored_pre_registration(self):
        path = self.folder / "new.db"
        k.init(path, kit.SCOPE, kit.CONFIG, 1)
        self.assertEqual(
            k.apply(path, "reader", reader(self.a, now=3))["result"], "older"
        )
        self.assertEqual(k.apply(path, "reader", reader(self.c))["inbox"], {})

    def test_role_and_clock(self):
        self.act(self.c)
        with self.assertRaises(ValueError):
            self.act(self.b)
        with self.assertRaises(ValueError):
            k.latest(self.db)
        with self.assertRaises(ValueError):
            k.apply(self.seller, "reader", reader(self.a))
        self.assertEqual(
            self.act(self.b, now=self.c["current"]["observed"])["result"], "older"
        )
        self.assertEqual(self.act(self.d)["result"], "current")

    def test_expiry(self):
        self.act(self.a)
        until = self.act(self.c)["inbox"]["one"]["until"]
        self.assertTrue(self.act(self.c, now=until - 1)["inbox"])
        self.assertEqual(self.act(now=until)["withdrawn"], ["one"])
        self.assertEqual(self.act(self.c, now=until)["result"], "expired")
        renewed = deepcopy(self.c)
        renewed["current"]["observed"] = until
        self.assertFalse(self.act(renewed)["inbox"])

    def test_cancel_while_open(self):
        self.act(self.a)
        self.act(self.c)
        self.assertEqual(self.act(now=0, cancel=["one"])["withdrawn"], ["one"])
        self.assertFalse(self.act(self.c)["inbox"])
        self.assertFalse(self.act(self.d)["inbox"])
        with self.assertRaises(FileExistsError):
            k.init(self.db, kit.SCOPE, kit.CONFIG)

    def test_reject_inputs(self):
        self.act(self.a)
        for packet in (
            self.c | {"series": "other"},
            self.c | {"lastShort": [0, 1, True, 0]},
            self.c | {"secret": True},
            self.c | {"lastShort": [0, 2, 3, 0]},
        ):
            with self.assertRaises(ValueError):
                self.act(packet)
        with self.assertRaises(ValueError):
            self.act(self.c, cancel=["one"])
        self.assertEqual(self.act(self.c)["changed"], ["one"])

    def test_conflicting_record(self):
        self.act(self.a)
        self.act(self.c)
        result = self.act(self.c | {"lastShort": [0, 0, 0, 0]})
        self.assertEqual((result["result"], result["withdrawn"]), ("conflict", ["one"]))
        self.assertEqual(self.act(self.c)["result"], "conflict")
        self.assertFalse(self.act(self.d)["inbox"])

    def test_regressing_marker(self):
        self.act(self.b)
        self.assertEqual(
            self.act(self.c | {"lastShort": [0, 0, 0, 0]})["result"], "conflict"
        )

    def test_clock_and_noop(self):
        def write(row):
            return k.apply(self.seller, "seller", row)

        self.assertEqual(write(self.rows[0]), self.a)
        self.assertEqual(write(self.rows[0]), self.a)
        with self.assertRaises(ValueError):
            write(self.rows[1] | {"observed": 0})
        self.assertEqual(k.latest(self.seller), self.a)
        self.assertEqual(write(self.rows[1]), self.b)
        with self.assertRaises(ValueError):
            write(self.rows[0])
        self.assertEqual(write(self.rows[2]), self.c)

    def test_db_checks(self):
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        link = self.folder / "link"
        link.symlink_to(self.db)
        with self.assertRaises(ValueError):
            k.apply(link, "reader", reader(self.a))
        os.link(self.db, self.folder / "other")
        with self.assertRaises(ValueError):
            self.act(self.a)

    def test_corrupt(self):
        db = sqlite3.connect(self.db)
        try:
            db.execute("UPDATE local_state SET body=?", (b"{}",))
            db.commit()
        finally:
            db.close()
        with self.assertRaises(ValueError):
            self.act(self.a)

    def test_no_budget_leak(self):
        for row in self.rows:
            packet = k.apply(self.seller, "seller", row)
            self.assertEqual(set(packet), {"current", "series", "lastShort", "format"})
        self.assertNotIn(b'"one"', self.seller.read_bytes())
        self.assertNotIn(b'"cap"', self.seller.read_bytes())

    def test_mcp_notifications_and_recent_read(self):
        k.apply(self.seller, "seller", self.rows[0])
        session = mcp.Session(self.seller, "shop", kit.SCOPE["skus"], "local1")
        session.listeners[None] = session.at
        for row in self.rows[1:3]:
            k.apply(self.seller, "seller", row)
        self.assertEqual(json.loads(session.read()), self.c)
        self.assertEqual(len(session.updates()), 1)
        self.assertFalse(session.updates())
        self.assertEqual(json.loads(session.read()), self.c)

    def test_subscribe_real_pipe(self):
        app = self.folder / "LotKeep.pyz"
        app.write_bytes(kit.app())
        k.apply(self.seller, "seller", self.rows[0])
        with mcp.server(app, self.seller, kit.SCOPE) as conn:
            self.assertEqual(conn.read(kit.SCOPE), self.a)
            k.apply(self.seller, "seller", self.rows[1])
            self.assertEqual(conn.receive()["params"], PARAM)
            self.assertEqual(conn.read(kit.SCOPE), self.b)

    def test_two_fresh_processes(self):
        app = self.folder / "LotKeep.pyz"
        app.write_bytes(kit.app())

        def send(frame):
            raw = subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", str(app), "reader", str(self.db)],
                input=k.encode(reader(frame)),
                timeout=6,
            )
            return json.loads(raw)

        send(self.a)
        self.assertEqual(send(self.c)["changed"], ["one"])
        self.assertEqual(send(self.c)["changed"], [])


class Capture(unittest.TestCase):
    def test_replay(self):
        result = lab.report()
        self.assertEqual(lab.old.lab.canonical(result), lab.OUT.read_bytes())
        lanes = result["screens"]["lanes"]
        self.assertEqual(
            [row["timely"]["500"] for row in lanes.values()], [4, 8, 28, 20]
        )
        self.assertEqual([row["false"] for row in lanes.values()], [0, 0, 12, 0])

    def test_no_shortcut(self):
        doc = lab.load("first")
        doc["rows"][2]["wire"]["lastShort"][1] = 0
        with self.assertRaises((ValueError, RuntimeError, AssertionError)):
            lab.verify(doc)
