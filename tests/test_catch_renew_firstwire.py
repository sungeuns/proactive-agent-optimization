import json
import sqlite3
import subprocess as sp
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_firstwire as run
from optional import catch_renew_firstwire_extra as extra
from tools import offerwatch_renew_firstwire as reader


class Measurement(unittest.TestCase):
    def test_bytes_and_paired(self):
        doc = run.frozen()
        r = doc["calculator"]
        self.assertEqual(len(doc["runs"]), 18)
        self.assertEqual(r["poll5"]["frames"], 2 * 8858898)
        self.assertEqual(r["shared"]["bytes"], 25535436)
        self.assertEqual(r["public"]["short"], 98307)
        self.assertGreater(r["poll5"]["bytes"], 400 * r["shared"]["bytes"])
        self.assertLess(r["poll5"]["cpu_us"], 2 * r["shared"]["cpu_us"])
        for k in ["short", "long"]:
            self.assertEqual(r["public"][k], r["shared"][k])
            self.assertEqual(r["cursor5"][k], r["poll5"][k])
        self.assertLess(r["cursor1"]["bytes"], r["shared"]["bytes"])

    def test_corruption(self):
        for key in (
            "begins",
            "products",
            "short",
            "returned",
            "sent",
            "events",
            "responseFrames",
        ):
            rows = deepcopy(run.frozen()["runs"])
            rows[2][key] += 1
            with self.assertRaises(ValueError):
                run.summary(rows)
        with self.assertRaises(ValueError):
            run.read("bad 1", ["bad"])

    def test_spike_shape(self):
        table = extra.summarize(extra.frozen())
        self.assertEqual(table["cursor150s"], 3124404)
        self.assertLess(table["clustered-public"], table["clustered-shared"])
        self.assertGreater(table["dispersed-public"], table["dispersed-shared"])
        self.assertEqual(table["clustered-shared"], table["dispersed-shared"])


class LocalWatch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.shop = Path(folder.name) / "shop.db"
        self.device = Path(folder.name) / "device.db"
        self.base = {
            "store": "k",
            "sku": "A",
            "at": 1,
            "until": 1000,
            "total": 120000,
            "stock": 1,
        }
        self.call = reader.run
        self.call("post", self.shop, self.base)
        self.call(
            "watch",
            self.device,
            {"store": "k", "sku": "A", "at": 10, "until": 950, "cap": 110000},
        )

    def post(self, t, p, **updates):
        return self.call("post", self.shop, self.base | {"at": t, "total": p} | updates)

    def page(self):
        return self.call("page", self.shop, self.call("where", self.device))

    def sync(self):
        return self.call("ingest", self.device, self.page())

    def quote(self):
        return self.call("quote", self.shop, self.call("ask", self.device))

    def test_public(self):
        self.post(20, 120000, sku="B")
        self.post(21, 99000, sku="B")
        self.post(22, 110000)
        self.assertEqual(self.call("where", self.device), {"store": "k", "after": 0})
        self.assertEqual(
            self.page()["changes"],
            [{"seq": 1, "sku": "B", "at": 21}, {"seq": 2, "sku": "A", "at": 22}],
        )
        self.sync()
        q = self.quote()
        self.assertEqual(
            self.call("show", self.device, q, 30),
            {"status": "alert", "sku": "A", "total": 110000, "until": 950},
        )
        self.assertEqual(self.call("show", self.device, q, 30)["status"], "issued")

    def test_bad_page(self):
        self.post(20, 115000)
        self.post(21, 109000)
        page = self.page()
        wrong = deepcopy(page)
        wrong["changes"][1]["seq"] = 3
        for value in [
            wrong,
            page | {"tail": 0},
            page | {"store": "wrong"},
            page | {"cap": 12},
            page | {"changes": page["changes"][:1]},
        ]:
            with self.assertRaises(ValueError):
                self.call("ingest", self.device, value)
            self.assertEqual(self.call("where", self.device)["after"], 0)
            self.assertEqual(self.call("ask", self.device)["status"], "quiet")
        self.sync()
        with self.assertRaises(ValueError):
            self.call("ingest", self.device, page)
        self.assertEqual(self.call("ask", self.device), {"sku": "A", "store": "k"})

    def test_page_limit(self):
        for t in range(11, 114):
            self.post(t, 120000 - t)
        self.assertEqual(self.sync(), {"after": 100, "pending": True, "more": True})
        self.assertEqual(self.sync(), {"after": 103, "pending": True, "more": False})
        self.assertEqual(self.page()["changes"], [])

    def test_consent_and_deadline(self):
        self.post(10, 108000)
        self.assertFalse(self.sync()["pending"])
        self.post(22, 105000, until=30)
        self.sync()
        q = self.quote()
        self.assertEqual(self.call("show", self.device, q, 30)["status"], "quiet")
        self.post(30, 103000)
        self.sync()
        self.assertEqual(
            self.call("show", self.device, self.quote(), 950)["status"], "expired"
        )

    def test_stock_cap_and_stale(self):
        self.post(120, 115000)
        self.sync()
        self.assertEqual(
            self.call("show", self.device, self.quote(), 121)["status"], "quiet"
        )
        self.post(140, 103000, stock=0)
        self.sync()
        self.assertEqual(
            self.call("show", self.device, self.quote(), 145)["status"], "quiet"
        )
        self.post(150, 100000)
        self.sync()
        for q in (self.base, self.base | {"at": 161}):
            self.assertEqual(self.call("show", self.device, q, 160)["status"], "retry")
        self.post(155, 105000)
        self.assertEqual(
            self.call("show", self.device, self.quote(), 160)["status"], "quiet"
        )

    def test_gap_or_retirement(self):
        self.post(1050, 99000, until=2000)
        self.assertEqual(self.page()["tail"], 0)
        self.call("retire", self.device)
        self.assertEqual(
            self.call("show", self.device, self.base, 120)["status"], "retired"
        )
        self.assertEqual(self.call("ask", self.device)["status"], "retired")

    def test_late_writes(self):
        with self.assertRaises(ValueError):
            self.post(1, 94000)
        with self.assertRaises(ValueError):
            self.post(40, 97000, stock=True)
        with self.assertRaises(ValueError):
            self.post(40, 97000, store="x")
        with self.assertRaises(ValueError):
            self.call("post", self.device, self.base)
        with self.assertRaises(ValueError):
            json.loads('{"sku":"a","sku":"b"}', object_pairs_hook=reader.distinct)

    def test_hard_stop_before_commit(self):
        self.post(35, 105000)
        page = self.page()
        code = """import sqlite3,os,sys,json,signal
from tools.offerwatch_renew_firstwire import agent
db=sqlite3.connect(sys.argv[1])
db.execute("BEGIN IMMEDIATE")
agent(db,"ingest",json.loads(sys.argv[2]),None)
os.kill(os.getpid(), signal.SIGKILL)"""
        if sys.platform == "win32":
            self.skipTest("POSIX signal")
        child = sp.run(
            [
                sys.executable,
                "-B",
                "-S",
                "-c",
                code,
                str(self.device),
                json.dumps(page),
            ],
            cwd=run.ROOT,
            check=False,
        )
        self.assertEqual(child.returncode, -9)
        self.assertEqual(self.call("where", self.device)["after"], 0)
        self.assertEqual(self.call("ask", self.device)["status"], "quiet")
        self.sync()
        self.assertEqual(self.quote()["at"], 35)

    def test_racing_consumers(self):
        self.post(51, 100000)
        self.sync()
        quote = json.dumps(self.quote()).encode()
        proc = [
            sys.executable,
            "-B",
            "-I",
            reader.__file__,
            "show",
            str(self.device),
            "61",
        ]
        children = [sp.Popen(proc, stdin=sp.PIPE, stdout=sp.PIPE) for _ in range(5)]
        for p in children:
            p.stdin.write(quote)
            p.stdin.close()
        states = []
        for p in children:
            states.append(json.loads(p.stdout.read())["status"])
            p.stdout.close()
            self.assertEqual(p.wait(timeout=10), 0)
        self.assertEqual(sorted(states), ["alert"] + ["issued"] * 4)
        with sqlite3.connect(self.device) as db:
            self.assertEqual(
                db.execute("select state from watch").fetchone(), ("issued",)
            )
        db.close()
