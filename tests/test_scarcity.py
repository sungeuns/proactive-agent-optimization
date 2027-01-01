"""A group cap is cumulative. Carts and display are still up to the authorized agent."""

import json
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.scarcity import design, order, sample, step


class Sale(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "sale.sqlite"

    def call(self, op, at=0, rev=1, sale="S-1", **kwargs):
        return step(self.db, {"op": op, "at": at, "rev": rev, "sale": sale, **kwargs})

    def publish(self, limit=1, **kw):
        return self.call("publish", limit=limit, end=10, **kw)

    def propose(self, **kw):
        return self.call("offer", turn=1, ready=[[2, 2], [1, 1]], **kw)

    def answer(self, t=1, o=1, ok=True, **kw):
        return self.call("finish", operator=o, ticket=t, ok=ok, **kw)

    def test_reopening_and_replay(self):
        report = [step(self.db, {**e, "rev": 1, "sale": "S-1"}) for e in sample()]
        self.assertEqual(report[3], {"checks": [[2, 2]], "before": 8})
        self.assertEqual(report[4], {"issue": True, "accepted": True})
        self.assertEqual(report[5], {"issue": False, "accepted": False})
        self.assertEqual(report[6]["states"], {"issued": 1, "passed": 1})
        with closing(sqlite3.connect(self.db)) as db:
            cols = {c[1] for c in db.execute("PRAGMA table_info(checks)")}
            self.assertEqual(cols, {"operator", "state", "deadline", "ticket"})

    def test_contention_and_lost_replies(self):
        self.publish(parallel=4)
        tickets = self.call("offer", turn=1, ready=[[i, 1] for i in range(1, 6)])[
            "checks"
        ]
        with ThreadPoolExecutor(max_workers=8) as pool:
            receipts = list(
                pool.map(lambda pair: self.answer(pair[1], pair[0]), tickets * 8)
            )
        self.assertEqual(sum(x["accepted"] for x in receipts), 4)
        self.assertEqual(sum(x["issue"] for x in receipts), 1)
        self.assertEqual(self.call("status")["states"], {"issued": 1, "full": 3})
        self.assertEqual(self.call("offer", turn=2, ready=[[5, 1]])["checks"], [])

    def test_two_writers_one_turn(self):
        self.publish()

        def submit(_):
            try:
                return self.propose()["checks"]
            except ValueError:
                return []

        with ThreadPoolExecutor(max_workers=6) as pool:
            outcomes = list(pool.map(submit, range(12)))
        self.assertEqual(sum(map(len, outcomes)), 1)
        self.assertEqual(self.call("status")["turn"], 1)

    def test_expiry_frees_and_issued_does_not(self):
        self.publish()
        self.propose()
        with self.assertRaises(ValueError):
            self.call("offer", at=4, turn=2, ready=[[2, 1]])
        self.assertFalse(self.answer(at=5)["issue"])
        second = self.call("offer", at=6, turn=2, ready=[[1, 1], [2, 1]])
        self.assertEqual(second, {"checks": [[2, 2]], "before": 10})
        self.assertTrue(self.answer(2, 2, at=9)["issue"])
        self.assertEqual(
            self.call("status", at=10)["states"], {"expired": 1, "issued": 1}
        )
        with self.assertRaises(ValueError):
            self.call("publish", at=10, rev=2, end=20, limit=2)

    def test_early_close_reopen_and_reduce(self):
        self.publish(limit=2)
        self.propose()
        self.assertTrue(self.answer()["issue"])
        self.publish(limit=0, rev=2, at=1)
        with self.assertRaises(ValueError):
            self.answer(2, 2, at=1)
        self.assertFalse(self.answer(2, 2, at=2, rev=2)["accepted"])
        self.publish(limit=1, rev=3, at=3)
        self.assertEqual(
            self.call("offer", at=4, turn=2, rev=3, ready=[[2, 1]])["checks"], []
        )
        self.publish(limit=2, rev=4, at=5)
        self.assertEqual(
            self.call("offer", at=5, turn=3, rev=4, ready=[[2, 1]])["checks"], [[2, 3]]
        )
        self.assertTrue(self.answer(3, 2, rev=4, at=6)["issue"])
        self.assertEqual(
            self.call("status", rev=4, at=6)["states"], {"void": 1, "issued": 2}
        )

    def test_no_cross_sale_or_rollback_or_unexpected_fields(self):
        self.publish(at=1)
        self.publish(at=1)
        for patch in (
            {"rev": 2},
            {"at": 0},
            {"sale": "OTHER"},
            {"price": 0},
            {"email": "x"},
        ):
            with self.assertRaises(ValueError):
                self.propose(**{"at": 1, **patch})
        with self.assertRaises(ValueError):
            self.publish(2, at=1)
        self.propose(at=2)
        self.assertFalse(self.answer(o=2, at=2)["accepted"])
        with self.assertRaises(ValueError):
            self.answer(ok=1, at=2)
        self.assertTrue(self.answer(at=2)["issue"])

    def test_invalid_and_end_exclusive(self):
        for cap in (True, -1, 1001, None, 1.0):
            with self.assertRaises(ValueError):
                self.publish(cap)
        self.publish()
        self.propose(at=8)
        with self.assertRaises(ValueError):
            self.answer(at=10)
        self.assertEqual(self.call("status", at=10)["states"], {"expired": 1})

    def test_order_and_queue(self):
        self.assertEqual(order([[1, 3], [2, 1], [3, 2]], 2, 5), [3, 1, 2, 3, 1])
        for ready in (
            [],
            [[1, 1], [1, 1]],
            [[0, 1]],
            [[1001, 1]],
            [[1, False]],
            [[1]],
            ["x"],
        ):
            with self.assertRaises(ValueError):
                order(ready, 0, 1)

    def test_prior_plan_and_immutable_queue(self):
        params = [100, 50, 3, True]
        self.assertEqual(self.publish(plan=params)["sizes"], [2, 6, 92])
        with self.assertRaises(ValueError):
            self.propose()
        with self.assertRaises(ValueError):
            self.publish(plan=[100, 50, 3], rev=2)
        first = self.call("offer", turn=1)
        self.assertEqual(first["checks"], [[1, 1], [2, 2]])
        for op, ticket in first["checks"]:
            self.assertFalse(self.answer(ticket, op, False)["issue"])
        batch = self.call("offer", turn=2)["checks"]
        self.assertEqual(batch, [[i, i] for i in range(3, 9)])
        for op, ticket in reversed(batch):
            self.assertEqual(self.answer(ticket, op)["issue"], op == 8)
        with self.assertRaises(ValueError):
            self.call("offer", turn=3)
        self.assertEqual(
            self.call("status")["states"], {"passed": 2, "full": 5, "issued": 1}
        )

    def test_plan_cli_and_duplicate_fields(self):
        command = [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).resolve().parents[1] / "tools/scarcity.py"),
        ]
        result = subprocess.check_output(command + ["plan"], input=b"[100,50,3,10]")
        self.assertEqual(json.loads(result)["sizes"], [1, 2, 4])
        r = subprocess.run(
            command + ["step", self.db],
            input=b'{"sale":"S","op":"publish","rev":1,"at":0,"end":5,"limit":0,"limit":1}',
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.db.exists())
        for args in (
            (201, 3, 2),
            (1, 0, 1),
            (100, 101, 2),
            (100, 50, 4),
            (100, 50, 3, 1),
        ):
            with self.assertRaises(ValueError):
                design(*args)
