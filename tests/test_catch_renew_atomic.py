"""Transaction, receipt recovery and replay tests for the offline seller pilot."""

import copy
import itertools
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from optional import catch_renew_atomic as trial
from tools import offerwatch_renew_atomic as atomic

HEAD = atomic.HEADER
cal = atomic.step.cal
HOLD = atomic.keeper.protocol.ERRORS
BASE = HEAD + b"A,10,11,90,70\nB,10,11,80,60\nA,20,21,90,90\nB,20,21,80,60\n"
THIRD = HEAD + b"B,30,31,80,60\nA,30,31,90,70\n"
FOURTH = HEAD + b"A,40,41,90,70\nB,40,41,80,80\n"


def extend(base, panel):
    return base + panel[len(HEAD) :]


CRASH = """
import os
from pathlib import Path
import sys
from tools import offerwatch_renew_atomic as api
mode,path,receipt=sys.argv[1:]
panel=sys.stdin.buffer.read()
with api.Seller(Path(path),"Shop") as seller:
    if mode=="before":
        save=api._save
        def interrupt(*args):
            save(*args)
            os._exit(31)
        api._save=interrupt
        seller.db.execute("PRAGMA cache_size=1")
    seller.append(panel,receipt)
    os._exit(32)
"""


class SellerFixture(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.path = self.home / "가격 #?.sqlite"

    def create(self, raw=BASE):
        return atomic.initialize(self.path, "Shop", raw)

    def seller(self):
        return atomic.Seller(self.path, "Shop")

    def crash(self, receipt, panel, mode):
        child = subprocess.run(
            [sys.executable, "-B", "-S", "-c", CRASH, mode, str(self.path), receipt],
            cwd=trial.data.cal.ROOT,
            input=panel,
            capture_output=True,
            check=False,
            timeout=8,
        )
        self.assertEqual(child.returncode, 31 if mode == "before" else 32, child.stderr)
        self.assertEqual((child.stdout, child.stderr), (b"", b""))

    def test_precommit_process_death_leaves_prior_history(self):
        old = self.create()
        self.crash(old.receipt, THIRD, "before")
        with self.seller() as seller:
            self.assertEqual(seller.read(old.receipt), old.packet)
            self.assertEqual(seller.history(old.receipt), BASE)
            with self.assertRaises(HOLD):
                seller.recover(THIRD, old.receipt)
            nxt = seller.append(THIRD, old.receipt)
            self.assertEqual(seller.history(nxt.receipt), extend(BASE, THIRD))

    def test_committed_before_host_saved_receipt_recovers_only_exact_retry(self):
        old = self.create()
        self.crash(old.receipt, THIRD, "after")
        with self.seller() as seller:
            with self.assertRaises(HOLD):
                seller.read(old.receipt)
            with self.assertRaises(HOLD):
                seller.append(THIRD, old.receipt)
            for wrong in (FOURTH, THIRD.replace(b"80,60", b"80,59")):
                with self.assertRaises(HOLD):
                    seller.recover(wrong, old.receipt)
            with self.assertRaises(HOLD):
                seller.recover(THIRD, "0" * 64)
            nxt = seller.recover(THIRD, old.receipt)
            self.assertEqual(seller.read(nxt.receipt), cal.pack(extend(BASE, THIRD)))
            self.assertEqual(seller.recover(THIRD, old.receipt), nxt)
            last = seller.append(FOURTH, nxt.receipt)
            with self.assertRaises(HOLD):
                seller.recover(THIRD, old.receipt)
            self.assertEqual(seller.recover(FOURTH, nxt.receipt), last)

    def test_replaced_database_requires_the_actual_latest_trusted_receipt(self):
        old = self.create()
        original = self.path.read_bytes()
        with self.seller() as seller:
            newest = seller.append(THIRD, old.receipt)
        replacement = self.home / "backup"
        replacement.write_bytes(original)
        replacement.chmod(0o600)
        replacement.replace(self.path)
        with self.seller() as seller:
            with self.assertRaises(HOLD):
                seller.read(newest.receipt)
            with self.assertRaises(HOLD):
                seller.append(FOURTH, newest.receipt)
            with self.assertRaises(HOLD):
                seller.recover(THIRD, newest.receipt)
            # Restoring the external receipt too is explicitly outside the guarantee.
            self.assertEqual(seller.read(old.receipt), old.packet)
        backup = self.path.with_suffix(".old")
        self.path.replace(backup)
        fresh = self.create()
        self.assertNotEqual(fresh.receipt, old.receipt)
        with self.seller() as seller, self.assertRaises(HOLD):
            seller.read(old.receipt)

    def test_explicit_init_and_binding(self):
        with self.assertRaises(HOLD):
            self.seller()
        for raw in (
            BASE[:-1],
            BASE.replace(b"\n", b"\r\n"),
            b"\xef\xbb\xbf" + BASE,
            bytearray(BASE),
        ):
            with self.assertRaises(HOLD):
                self.create(raw)
            self.assertFalse(self.path.exists())
        self.home.chmod(0o755)
        with self.assertRaises(HOLD):
            self.create()
        self.home.chmod(0o700)
        item = self.create()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(HOLD):
            self.create()
        with atomic.Seller(self.path, "Other") as seller, self.assertRaises(HOLD):
            seller.read(item.receipt)
        alias = self.home / "copy"
        alias.write_bytes(self.path.read_bytes())
        alias.chmod(0o600)
        with atomic.Seller(alias, "Shop") as seller, self.assertRaises(HOLD):
            seller.read(item.receipt)
        with self.seller() as seller:
            self.assertEqual(
                seller.db.execute("PRAGMA journal_mode").fetchone(), ("wal",)
            )
            self.assertEqual(seller.db.execute("PRAGMA synchronous").fetchone(), (2,))
            self.path.chmod(0o644)
            with self.assertRaises(HOLD):
                seller.read(item.receipt)
            self.path.chmod(0o600)
        os.link(self.path, self.home / "link")
        with self.assertRaises(HOLD):
            self.seller()

    def test_invalid_tokens_and_unordered_or_incomplete_panels_do_not_write(self):
        prior = self.create()
        with self.seller() as seller:
            for bad in (
                None,
                True,
                "",
                "0" * 64,
                prior.receipt.encode(),
                prior.receipt + "\n",
            ):
                with self.assertRaises(HOLD):
                    seller.read(bad)
                with self.assertRaises(HOLD):
                    seller.append(THIRD, bad)
            for raw in (
                None,
                bytearray(THIRD),
                THIRD[:-1],
                THIRD.replace(b"\n", b"\r\n"),
                THIRD[: len(HEAD)],
                THIRD.replace(b",30,", b",21,"),
                THIRD.replace(b"A,", b"C,"),
                THIRD.replace(b"A,", b"B,"),
                THIRD.replace(b",31,", b",32,", 1),
                THIRD.replace(b"90,70", b"90,91"),
                THIRD.replace(b"90,70", b"90,070"),
                extend(THIRD, FOURTH),
                THIRD[: THIRD.rfind(b"A,")],
                HEAD + b"x" * cal.LIMIT + b"\n",
            ):
                with self.assertRaises(HOLD):
                    seller.append(raw, prior.receipt)
            self.assertEqual(seller.history(prior.receipt), BASE)
            nxt = seller.append(THIRD, prior.receipt)
            with self.assertRaises(HOLD):
                seller.append(THIRD, nxt.receipt)
            self.assertEqual(seller.history(nxt.receipt), extend(BASE, THIRD))

    def test_maximum_rows_enforced_across_transactions(self):
        first = HEAD + "".join(f"A,{i},{i},8,5\n" for i in range(1, 5000)).encode()
        item = self.create(first)
        with self.seller() as seller:
            last = seller.append(HEAD + b"A,5000,5000,8,5\n", item.receipt)
            with self.assertRaises(HOLD):
                seller.append(HEAD + b"A,5001,5001,8,5\n", last.receipt)
            self.assertEqual(seller.history(last.receipt), first + b"A,5000,5000,8,5\n")

    def test_commit_aborts_both_updates_on_second_write_failure(self):
        old = self.create()
        with self.seller() as seller:
            seller.db.execute(
                "CREATE TEMP TRIGGER reject BEFORE INSERT ON current BEGIN SELECT raise(ABORT,'stop'); END"
            )
            with self.assertRaises(HOLD):
                seller.append(THIRD, old.receipt)
            self.assertEqual(seller.history(old.receipt), BASE)
            self.assertFalse(seller.db.in_transaction)

    def test_history_mutation_and_corruption(self):
        item = self.create()
        with self.seller() as seller:
            for sql in (
                "DELETE FROM history",
                "UPDATE history SET body=x'00'",
                "INSERT OR REPLACE INTO history VALUES(1,x'00')",
                "INSERT INTO history VALUES(3,x'00')",
            ):
                with self.assertRaises(sqlite3.Error), seller.db:
                    seller.db.execute(sql)
            newest = seller.append(THIRD, item.receipt)
        # Model damage to an early price even when the resulting public JSON is identical.
        other = BASE.replace(b"90,70", b"90,69", 1)
        self.assertEqual(cal.pack(extend(other, THIRD)), newest.packet)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER fixed")
            db.execute("UPDATE history SET body=? WHERE seq=1", (other[len(HEAD) :],))
        with self.seller() as seller:
            with self.assertRaises(HOLD):
                seller.read(newest.receipt)
            with self.assertRaises(HOLD):
                seller.append(FOURTH, newest.receipt)
            with self.assertRaises(HOLD):
                seller.recover(THIRD, item.receipt)

    def test_packet_damage_and_detached_state(self):
        old = self.create()
        with self.seller() as seller:
            with seller.db:
                seller.db.execute(
                    "UPDATE current SET packet=?",
                    (cal.pack(BASE.replace(b"80,60", b"80,59")),),
                )
            with self.assertRaises(HOLD):
                seller.read(old.receipt)
            with self.assertRaises(HOLD):
                seller.append(THIRD, old.receipt)
        waiting = self.seller()
        replacement = self.home / "copy"
        replacement.write_bytes(self.path.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(self.path)
        with self.assertRaises(HOLD), waiting:
            pass

    def test_same_receipt_only_allows_one_commit(self):
        old = self.create()
        gate = Barrier(3, timeout=5)

        def write(panel):
            with self.seller() as seller:
                gate.wait()
                try:
                    return seller.append(panel, old.receipt)
                except ValueError:
                    return None

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(write, [THIRD, THIRD, FOURTH]))
        (winner,) = [item for item in results if item]
        with self.seller() as seller:
            self.assertEqual(seller.read(winner.receipt), winner.packet)
            self.assertEqual(
                seller.db.execute("SELECT count(*) FROM history").fetchone(), (2,)
            )

    def test_one_hundred_products_and_mixed_regular_prices(self):
        def panel(i):
            return (
                HEAD
                + "".join(
                    f"S{n},{2 * i},{2 * i + 1},{90 + i},{90 + i if (n + i) % 3 == 0 else 69}\n"
                    for n in range(100)
                ).encode()
            )

        raw = extend(panel(1), panel(2))
        head = self.create(raw)
        with self.seller() as seller:
            for i in range(3, 12):
                frame = panel(i)
                raw = extend(raw, frame)
                with patch.object(
                    cal, "pack", side_effect=AssertionError("full reparse")
                ):
                    head = seller.append(frame, head.receipt)
                self.assertEqual(head.packet, cal.pack(raw))
            self.assertEqual(seller.history(head.receipt), raw)

    def test_durable_host_receipt_rejects_partial_or_missing_record(self):
        first = self.create()
        path = self.home / "receipts"
        with self.assertRaises(HOLD):
            trial.get(path, 1)
        trial.put(path, 0, first.receipt)
        self.assertEqual(trial.get(path, 1), first.receipt)
        with self.assertRaises(HOLD):
            trial.put(path, 0, first.receipt)
        with path.open("ab") as f:
            f.write(b"9ff")
        for index in (1, 2):
            with self.assertRaises(HOLD):
                trial.get(path, index)
            with self.assertRaises(HOLD):
                trial.put(path, index, first.receipt)


class StoredResults(unittest.TestCase):
    def test_trial_records(self):
        doc = json.loads(trial.FILE.read_bytes())
        summary = trial.verify(doc)
        self.assertEqual(summary["outputs_per_pass"], 784)
        self.assertEqual(summary["passes"], 3)
        for field in ("sources", "digests", "runs"):
            bad = copy.deepcopy(doc)
            bad[field] = []
            with self.assertRaises(HOLD):
                trial.verify(bad)
        for turn, key in itertools.product(range(trial.PASSES), trial.prior.KEYS):
            row = doc["runs"][turn][key]
            self.assertEqual(sorted(row["order"]), sorted(trial.METHODS))
            self.assertEqual(len(row["measurements"]), 5)
