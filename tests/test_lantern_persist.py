"""Durability, transport ordering and negative controls."""

import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_persist as study
from tools.lantern_persist import PATHS, Inbox


class Recovery(unittest.TestCase):
    def test_checkpoint_and_newer_revision(self):
        with TemporaryDirectory() as root:
            p = Path(root) / "local.db"
            for path in PATHS:
                file = p.with_name(path + ".db")
                with closing(sqlite3.connect(file)) as db:
                    self.assertTrue(Inbox(db, path).receive(4))
                with (
                    closing(sqlite3.connect(file)) as db,
                    closing(sqlite3.connect(file)) as other,
                ):
                    box = Inbox(db, path)
                    n = box.pending(permitted=True)
                    self.assertEqual(n, 4)
                    self.assertTrue(Inbox(other, path).receive(5))
                    box.checked(n)
                    self.assertEqual(box.pending(permitted=True), 5)
                    box.checked(5)
                    self.assertFalse(box.receive(4))
                    self.assertFalse(box.receive(5))
                    self.assertIsNone(box.pending(permitted=True))
                    for session in (True, False):
                        refresh = path == "audit" or path == "repair" and not session
                        self.assertEqual(
                            box.pending(permitted=True, resumed=True, session=session),
                            0 if refresh else None,
                        )
                    box.receive(6)
                    self.assertIsNone(box.pending(permitted=False))
                with closing(sqlite3.connect(file)) as db:
                    box = Inbox(db, path)
                    self.assertFalse(box.receive(7))
                    self.assertIsNone(box.pending(permitted=True, resumed=True))

    def test_errors_leave_no_receipt(self):
        with closing(sqlite3.connect(":memory:")) as db:
            box = Inbox(db, "sync")
            db.execute(
                "CREATE TRIGGER denied BEFORE UPDATE ON persist BEGIN SELECT RAISE(FAIL,'storage failed'); END"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                box.receive(1)
            self.assertFalse(db.in_transaction)
            self.assertIsNone(box.pending(permitted=True))
            db.execute("DROP TRIGGER denied")
            self.assertTrue(box.receive(1))
            with self.assertRaises(ValueError):
                Inbox(db, "repair")
            self.assertEqual(box.pending(permitted=True), 1)

    def test_input_and_transaction(self):
        with closing(sqlite3.connect(":memory:")) as db:
            with self.assertRaises(ValueError):
                Inbox(db, "other")
            box = Inbox(db, "manual")
            for value in (None, "4", 0, -1, 1.0, True, 2**63):
                with self.assertRaises(ValueError):
                    box.receive(value)
            for value in (None, "4", 0, 1, 1.0):
                with self.assertRaises(ValueError):
                    box.pending(permitted=value)
            with self.assertRaises(ValueError):
                box.checked(1)
            db.execute("BEGIN")
            with self.assertRaises(ValueError):
                box.receive(2)
            self.assertTrue(db.in_transaction)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = study.load()

    def test_totals(self):
        data = study.check(self.source)
        total = study.summary(data)
        self.assertEqual(len(data), 12)
        for fmt in ("html", "json"):
            self.assertEqual(
                [
                    (total[fmt + "_" + k]["shown"], total[fmt + "_" + k]["http"])
                    for k in PATHS
                ],
                [(5, 33), (7, 41), (6, 37), (8, 45), (9, 50)],
            )
        for r in data.values():
            for p in PATHS:
                for field in ("wake", "dup", "stored", "http", "acks", "shown"):
                    self.assertEqual(r["html_" + p][field], r["json_" + p][field])
        self.assertTrue(all(t["http"] == 1 for t in data["revoked"].values()))
        self.assertEqual(
            [self.source[k] for k in ("guests", "requests", "orders")], [94, 463, 0]
        )

    def reject(self, i, path, change):
        doc = deepcopy(self.source)
        obj = doc["rows"][i]
        for k in path[:-1]:
            obj = obj[k]
        obj[path[-1]] = change
        with self.assertRaises(RuntimeError):
            study.check(doc)

    def test_reject_false_receipt(self):
        for i, path, value in (
            (0, ["wire", "publish", "rc"], True),
            (3, ["wire", "first", "html_ram", "code"], 0),
            (3, ["wire", "first", "html_ram", "steps", 4, 1], "commit"),
            (3, ["wire", "second", "json_manual", "steps", 1, 2], 2),
            (4, ["wire", "second", "json_sync", "steps", 1, 3], False),
            (4, ["wire", "second", "html_sync", "steps", 2, 2], True),
            (6, ["wire", "second", "json_sync", "session"], True),
            (7, ["wire", "second", "json_repair", "sent"], 0),
            (8, ["wire", "publish"], {}),
        ):
            self.reject(i, path, value)

    def test_reject_changed_commerce_or_timing(self):
        for i, path, value in (
            (0, ["probes", 0, "wire"], 0),
            (2, ["edits", 0, "limit"], 2),
            (2, ["lanes", "json_manual", "samples"], []),
            (3, ["arms", "html_ram", "wake"], 1),
            (6, ["closed"], self.source["rows"][6]["edits"][0]["finish"] + 10000),
            (8, ["arms", "html_audit", "repeat"], "ready"),
            (9, ["probes"], []),
            (10, ["wire", "revoked"], None),
            (11, ["arms", "html_audit", "reads"], []),
        ):
            self.reject(i, path, value)
