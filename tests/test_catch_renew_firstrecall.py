"""Check private bindings, storage, actual CLI streams and retained reference observations."""

import json
import select
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from optional import catch_renew_firstrecall as study
from optional import catch_renew_firstrecall_examples as examples
from tools import offerwatch_renew_firstrecall_demo as demo

host, db = demo.recall, demo.db


class Ledger(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "my #1.db"
        self.t = 1000
        self.clock = lambda: self.t
        db.create(self.path, 20, 2, 2, 8000, ttl=1500, clock=self.clock)
        self.batch = self.tx(
            "batch",
            entries=[["cart1", 1, 0, 5, 7000], ["cart2", 0, 1, 5, 7000]],
            policy="maximum",
        )
        self.first = self.tx("take", cart="cart1")
        self.second = self.tx("take", cart="cart2")
        self.receipts = {"A": self.first, "B": self.second}
        self.r = host.Reader(self.path, self.receipts, self.clock)
        self.addCleanup(self.r.close)

    def tx(self, op, **body):
        return db.transact(self.path, op, body, self.clock)

    def test_binding(self):
        for slot in ("", "cart1", "<tag>", "a ब", 0):
            with self.assertRaises(ValueError):
                host.bind(slot, self.first)
        for field, bad in (
            ("state", "held"),
            ("expires", 999),
            ("cutoff", False),
            ("amount", True),
            ("a", 2),
            ("taken", None),
            ("extra", 0),
        ):
            with self.assertRaises(ValueError):
                host.bind("A", {"grant": self.first["grant"] | {field: bad}})
        with self.assertRaises(ValueError):
            host.Reader(self.path, {"A": self.first, "B": self.first})
        with self.assertRaises(ValueError):
            host.Reader(self.path, {"cart2": self.first, "B": self.second})

    def test_private(self):
        before = self.path.read_bytes()
        for k, row in self.r.read().items():
            self.assertEqual(row, [k, 1000, 2500, 1000, "taken"])
            for html in (False, True):
                text = host.encode(row, html)
                self.assertNotIn("cart", text)
                self.assertNotIn("amount", text)
                self.assertNotIn("budget", text)
        self.assertEqual(before, self.path.read_bytes())

    def test_expire_without_write(self):
        self.r.read()
        self.t = 2499
        self.assertEqual(self.r.read()["A"][-1], "taken")
        self.t = 2500
        self.assertEqual(self.r.read()["B"][-1], "expired")
        self.assertEqual(self.r.queries, 1)
        self.t = 2498
        with self.assertRaises(ValueError):
            self.r.read()

    def test_missing(self):
        self.r.read()
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("DELETE FROM grants WHERE cart='cart1'")
            c.execute("UPDATE grants SET amount=2 WHERE cart='cart2'")
        self.assertEqual(
            [x[-1] for x in self.r.read().values()], ["unknown", "unknown"]
        )

    def test_lost_binding(self):
        self.r.read()
        self.path.rename(self.path.with_suffix(".old"))
        with self.assertRaises(OSError):
            self.r.read()
        db.create(self.path, 1, 1, 1, 8000, clock=self.clock)
        with self.assertRaises(ValueError):
            self.r.read()

    def test_withdrawal(self):
        self.r.read()
        self.t = 1010
        self.tx("withdraw", cart="cart1")
        self.assertEqual(self.r.read()["A"][-1], "withdrawn")
        self.assertEqual(self.r.read()["B"][-1], "taken")
        self.tx("use", cart="cart2")
        self.assertEqual(self.r.read()["B"][-1], "used")
        self.assertEqual(self.r.queries, 3)

    def test_revocation(self):
        self.r.read()
        self.tx("revise", revision=0, budget=20, stockA=0, stockB=1)
        self.assertEqual(self.r.read()["A"][-1], "revoked")
        self.tx("revise", revision=1, budget=20, stockA=2, stockB=2)
        with closing(host.Reader(self.path, self.receipts, self.clock)) as again:
            self.assertEqual(again.read()["A"][-1], "revoked")
            self.assertEqual(again.read()["B"][-1], "taken")

    def test_sticky(self):
        self.tx("withdraw", cart="cart2")
        self.r.read()
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("UPDATE grants SET state='taken' WHERE cart='cart2'")
        self.assertEqual(self.r.read()["B"][-1], "withdrawn")

    def test_batch_sizes(self):
        path = self.path.with_name("large")
        db.create(path, 0, 1000, 0, 10000, clock=self.clock)
        self.assertEqual(self.tx("report")["campaign"]["leftA"], 1)
        receipts = {}
        with closing(sqlite3.connect(path)) as c, c:
            for i in range(953):
                key = f"delivery{i}"
                c.execute(
                    "INSERT INTO grants VALUES(NULL,?,1,0,0,6000,2000,'taken',1000)",
                    (key,),
                )
                receipts[f"Q{i}"] = {"grant": db.lookup(c, key)}
        with closing(host.Reader(path, receipts, self.clock)) as r:
            self.assertEqual(len(r.read()), 953)
            self.assertEqual(r.queries, 3)
            self.assertTrue(all(v[-1] == "taken" for v in r.read().values()))
            self.assertEqual(r.queries, 3)

    def test_pipe(self):
        path = self.path.with_name("live")
        slots = study.live.campaign(path)
        file = path.with_suffix(".json")
        file.write_text(json.dumps(slots["slot3"]))
        args = [
            sys.executable,
            "-B",
            "-S",
            "-m",
            host.__name__,
            "recall",
            "--db",
            str(path),
            "--file",
            str(file),
            "--ticket",
            "slot3",
            "--follow",
        ]
        with subprocess.Popen(args, stdout=subprocess.PIPE, bufsize=0) as p:
            try:
                self.assertTrue(select.select([p.stdout], [], [], 5)[0])
                self.assertEqual(json.loads(p.stdout.readline())[-1], "taken")
                db.transact(path, "withdraw", {"cart": "C3"})
                out = p.communicate(timeout=5)[0]
                self.assertEqual(p.returncode, 0)
                self.assertEqual(json.loads(out.splitlines()[-1])[-1], "withdrawn")
            finally:
                if p.poll() is None:
                    p.terminate()
        for html in (True, False):
            result = subprocess.check_output(
                args + (["--html"] if html else []), timeout=5
            )
            self.assertIn(b"withdrawn", result)
            self.assertNotIn(b"C3", result)

    def test_demo(self):
        raw = [
            json.loads(x)
            for x in demo.rehearse(self.path.with_name("test"), clock=self.clock)
        ]
        self.assertEqual([x[4] for x in raw], ["taken"] * 4 + ["revoked"] * 2)
        self.assertEqual(raw[-1][0], "slot5")


class Screen(unittest.TestCase):
    def test_data(self):
        report = study.check()
        self.assertEqual(report["screen"]["counts"]["ok/slow"]["within150"], 6)
        self.assertEqual(report["repair"]["counts"]["silent/repair"]["pausedValid"], 0)
        self.assertEqual(report["seller"]["quiet/changes"]["queries"], 2)
        self.assertGreater(examples.check(), 10000)

    def test_priority(self):
        totals = examples.quick.check()["counts"]
        self.assertEqual(
            sum(totals[f"{t}/watch"]["within150"] for t in (0, 290, 570)), 18
        )
        self.assertEqual(totals["slow/watch"]["paused"], 0)
        data = examples.quick.frozen()
        data["trials"][0]["cards"][0]["push"]["watch"][0] = 9
        with self.assertRaises(ValueError):
            examples.quick.summarize(data)

    def test_bad_price(self):
        for k, fn in (
            ("price", lambda c: c["frames"]["json"][-1].__setitem__(2, "expired")),
            ("frame", lambda c: c["errors"].append("hidden")),
            ("body", lambda c: c["count"]["json"].__setitem__(1, 25)),
        ):
            with self.subTest(k=k):
                data = study.frozen()[0]
                fn(data["trials"][0]["cards"][0])
                with self.assertRaises(ValueError):
                    study.summarize(data)

    def test_bad_source(self):
        data = study.frozen()[1]
        data["reads"][0][2][30][-1] = 0
        with self.assertRaises(ValueError):
            study.bench(data)

    def test_wrong_target(self):
        data = study.frozen()[0]
        data["trials"][0]["result"]["revoked"] = ["C3", "C2"]
        with self.assertRaises(ValueError):
            study.summarize(data)
