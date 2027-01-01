"""Restart the portable Resume client across real, isolated Linux processes."""

import hashlib
import io
import json
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_window_resume_kit as kit

NAME = "OfferWatch-Resume"
APP = NAME + ".pyz"
DB = "private.db"
CLOSED = {"status": "withdrawn", "pending": None}
EMPTY = {
    "status": "empty",
    "scope": 0,
    "at": 0,
    "pin": None,
    "pending": None,
    "outcome": None,
    "claimed": 0,
}


def now():
    return time.time_ns() // 1_000_000


def canonical(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii")


def pin(raw):
    # The test has both endpoints of the controlled local channel.
    return hashlib.sha256(raw).hexdigest()


@unittest.skipUnless(sys.platform == "linux", "Resume uses atomic Linux renameat2")
class ResumeKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.build()
        kit.verify(cls.raw)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name).resolve() / NAME
        names = ("START.ko.md", APP, "catalog.csv", "private.csv", "applied.csv")
        with ZipFile(io.BytesIO(self.raw)) as z:
            self.assertCountEqual(z.namelist(), [NAME + "/" + k for k in names])
            z.extractall(temp.name)
        self.epoch = now() - 10_000

    def invoke(self, *args, body=b"", hold=False):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-S", APP, *map(str, args)],
            cwd=self.cwd,
            env={"TMPDIR": str(self.cwd)},
            input=body,
            capture_output=True,
            timeout=6,
            check=False,
        )
        self.assertEqual(proc.returncode, 2 if hold else 0, proc.stderr[:150])
        if hold:
            self.assertEqual(proc.stdout, b"")
            self.assertEqual(proc.stderr, b'{"status":"hold","sent":false}\n')
        else:
            self.assertEqual(proc.stderr, b"")
        return proc.stdout

    def command(self, *args):
        return json.loads(self.invoke(*args))

    def enroll(self, db=DB, watch="private.csv", hold=False):
        output = self.invoke(
            "enroll", db, "shop", self.epoch, "catalog.csv", watch, 5, hold=hold
        )
        if not hold:
            self.assertEqual(json.loads(output), EMPTY)
            self.assertEqual(stat.S_IMODE((self.cwd / db).stat().st_mode), 0o600)

    def publish(self, at, *, duration=5000, sale=20000, width=5, scope=0, hold=False):
        return self.invoke(
            "publish",
            "shop",
            self.epoch,
            "catalog.csv",
            "applied.csv",
            width,
            scope,
            at,
            at + duration,
            at + sale,
            hold=hold,
        )

    def receive(self, raw, db=DB, *, expected=None, hold=False):
        result = self.invoke(
            "receive",
            db,
            expected if expected is not None else pin(raw),
            body=raw,
            hold=hold,
        )
        if not hold:
            return json.loads(result)

    def recent_drop(self):
        # Enrollment has returned, so this real clock reading follows every enroll.
        at = now()
        offset = at - self.epoch
        path = self.cwd / "applied.csv"
        path.write_bytes(
            path.read_bytes()
            .replace(b",1000,", f",{offset - 1},".encode())
            .replace(b",2000,", f",{offset},".encode())
        )
        return at

    def test_reproducible_program_and_isolated_synthetic_handoff(self):
        self.assertEqual(kit.FILE.name, NAME + ".zip")
        self.assertEqual(self.raw, kit.build())
        with self.assertRaises(ValueError):
            kit.verify(self.raw[:-1])
        self.assertEqual(
            (self.cwd / "START.ko.md").read_bytes(), kit.GUIDE.read_bytes()
        )
        self.assertEqual((self.cwd / APP).read_bytes(), kit.app())
        with ZipFile(self.cwd / APP) as inner:
            paths = [f"tools/lantern_{module}.py" for module in kit.MODULES]
            self.assertCountEqual(
                inner.namelist(), ["tools/__init__.py", "__main__.py", *paths]
            )
            for path in paths:
                self.assertEqual(inner.read(path), (kit.ROOT / path).read_bytes())
        original = sorted(self.cwd.iterdir())
        self.assertIn(b"EXPECTED_SHA256", self.invoke("--help"))
        self.assertEqual(
            self.command("demo"),
            {
                "mode": "simulation",
                "entry_ms": 2000,
                "first": "accepted",
                "retry": "empty",
                "local_records": 1,
                "end": "withdrawn",
                "sent": False,
            },
        )
        self.assertEqual(sorted(self.cwd.iterdir()), original)

    def test_public_rows_are_group_scoped_and_pre_enrollment_drops_stay_silent(self):
        self.enroll()
        at = now()
        raw = self.publish(at, width=1, scope=0)
        doc = json.loads(raw)
        self.assertEqual(raw, canonical(doc))
        self.assertEqual(
            doc,
            {
                "format": "OfferWatch-Resume-preview-1",
                "series": "shop",
                "epoch": self.epoch,
                "catalog": pin(
                    canonical([["BOOK", 98000, 102000], ["PEN", 98000, 102000]])
                ),
                "width": 1,
                "scope": 0,
                "at": at,
                "firm": at + 5000,
                "sale": at + 20000,
                "rows": [["BOOK", 99000, [[99000, 101999, self.epoch + 2000]]]],
            },
        )
        self.assertNotIn(b"PEN", raw)
        self.receive(raw, hold=True)
        self.assertEqual(
            json.loads(self.publish(at, width=1, scope=1))["rows"],
            [["PEN", 102000, []]],
        )
        actual = self.publish(at)
        self.assertEqual(self.receive(actual), EMPTY | {"pin": pin(actual), "at": at})
        self.assertEqual(
            json.loads(self.publish(self.epoch + 2000 + 10800000))["rows"][0],
            ["BOOK", 99000, []],
        )

    def test_restarts_across_real_expiry_renewal_and_permanent_withdrawal(self):
        self.enroll()
        # A fresh process must not overwrite an existing registration.
        self.enroll(hold=True)
        at = self.recent_drop()
        raw = self.publish(at)
        pending = EMPTY | {
            "status": "pending",
            "at": at,
            "pin": pin(raw),
            "pending": {
                "sku": "BOOK",
                "origin": at,
                "total": 99000,
                "at": at,
                "until": at + 5000,
            },
        }
        self.assertEqual(self.receive(raw), pending)
        self.assertEqual(self.command("status", DB), pending)
        self.assertEqual(self.receive(raw), pending)
        # The original price is still held, but the remaining display margin is gone.
        cutoff = at + 5000 - 3630
        time.sleep(max(0, (cutoff + 1 - now()) / 1000))
        self.assertGreaterEqual(now(), cutoff)
        expired = pending | {"status": "expired", "pending": None}
        self.assertEqual(self.command("status", DB), expired)
        self.assertEqual(self.receive(raw), expired)
        newer = self.publish(now())
        restored = self.receive(newer)
        self.assertEqual(restored["status"], "pending")
        self.assertEqual(restored["pending"]["origin"], at)
        self.assertEqual(restored["pin"], pin(newer))
        self.receive(raw, hold=True)
        self.assertEqual(self.command("withdraw", DB), CLOSED)
        self.assertEqual(self.command("status", DB), CLOSED)
        self.assertEqual(self.receive(newer), CLOSED)
        self.assertEqual(self.command("withdraw", DB), CLOSED)
        self.enroll(hold=True)
        with closing(
            sqlite3.connect((self.cwd / DB).as_uri() + "?mode=ro", uri=True)
        ) as conn:
            self.assertEqual(
                conn.execute("SELECT role,state FROM pulse").fetchall(),
                [("resume-1", b'{"closed":true}')],
            )

    def test_same_public_pin_two_caps_and_sale_cutoff(self):
        (self.cwd / "private.csv").write_bytes(
            b"item,limit_krw,revoke_ms\nBOOK,99457,\n"
        )
        (self.cwd / "peer.csv").write_bytes(b"item,limit_krw,revoke_ms\nBOOK,102000,\n")
        self.enroll()
        self.enroll("peer.db", "peer.csv")
        at = self.recent_drop()
        raw = self.publish(at)
        for token in (b"99457", b"cap", b"watch", b"private", b"revoke", b"pending"):
            self.assertNotIn(token, raw)
        first = self.receive(raw)
        second = self.receive(raw, "peer.db")
        self.assertEqual((first["status"], second["status"]), ("pending", "empty"))
        self.assertEqual(first["pin"], second["pin"])
        self.assertNotIn(b"99457", canonical(first))
        short = self.publish(now(), sale=1)
        held = self.receive(short)
        self.assertEqual((held["status"], held["pending"]), ("expired", None))
        self.assertEqual(self.command("status", DB), held)

    def test_pin_binding_and_bad_evidence_never_advance_state(self):
        self.enroll()
        at = self.recent_drop()
        raw = self.publish(at)
        doc = json.loads(raw)
        self.receive(raw, expected="0" * 64, hold=True)
        for invalid in (
            raw[:-1],
            raw + b"\n",
            b'{"scope":0,' + raw[1:],
            b'{"secret":"PRIVATE"}',
        ):
            self.receive(invalid, hold=True)
        # Even a matching fixture pin does not excuse a different scope or chronology.
        for changes in (
            {"series": "shop2"},
            {"catalog": "f" * 64},
            {"scope": True},
            {"rows": doc["rows"][::-1]},
            {"rows": doc["rows"][:1]},
            {"rows": [["BOOK", 99000, [[99000, 101999, at + 1]]], doc["rows"][1]]},
            {"at": at + 60000, "sale": at + 62000, "firm": at + 61000},
            {"firm": at + 5001},
            {"sale": at},
        ):
            self.receive(canonical(doc | changes), hold=True)
        self.assertEqual(self.command("status", DB), EMPTY)
        self.receive(raw)
        self.receive(canonical(doc | {"sale": at + 21000}), hold=True)
        self.assertEqual(self.command("status", DB)["pin"], pin(raw))

    def test_hold_redacts_input_and_unsafe_database_paths(self):
        self.invoke("status", "missing-private.db", hold=True)
        self.assertFalse((self.cwd / "missing-private.db").exists())
        self.publish(self.epoch + 1999, hold=True)
        self.publish(now(), duration=5001, hold=True)
        self.publish(now(), width=100, scope=1, hold=True)
        self.invoke("deliver", "secret-customer.csv", hold=True)
        self.enroll()
        db = self.cwd / DB
        (self.cwd / "alias.db").symlink_to(db)
        self.invoke("withdraw", "alias.db", hold=True)
        db.chmod(0o644)
        self.invoke("status", DB, hold=True)
        db.chmod(0o600)
        self.assertEqual(self.command("status", DB), EMPTY)
