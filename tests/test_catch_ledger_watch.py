"""Receipt gating under restarts and the physical WooCommerce cart ledger."""

import concurrent.futures
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from optional import catch_ledger_woo as lab
from tools import offerwatch_catch_ledger_watch as w

EPOCH = 1800000000000
BASE = {
    "store": "shop1",
    "channel": "web",
    "currency": "KRW",
    "sku": "OW-LEDGER-01",
    "qty": 2,
}


def policy(**kwargs):
    return {
        **BASE,
        "consent": True,
        "until_ms": EPOCH + 1000000,
        "cap": 200000,
        "intent": "campaign",
        "step": 0,
        **kwargs,
    }


class Device(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        self.path = self.home / "local.db"
        self.t = EPOCH
        self.ref = self.act("start", policy())["watch"]

    def act(self, op, data=None, advance=0):
        self.t += advance
        return w.device(self.path, op, data, clock=lambda: self.t)

    def quote(self, **kwargs):
        return {
            **BASE,
            "watch": self.ref,
            "revision": 1,
            "checked_ms": self.t,
            "campaign": "R1",
            "active": True,
            "stock": True,
            "applied": True,
            "total": 194000,
            "end_ms": EPOCH + 600000,
            **kwargs,
        }

    def offer(self, **kwargs):
        return self.act("check", self.quote(**kwargs))

    def receipt(self, card, start, **updates):
        return {
            "outcome": "shown",
            "card": card,
            "start_ms": start,
            "stop_ms": start + 3000,
            **updates,
        }

    def test_replay_real_cart_amounts(self):
        doc = json.loads(lab.FILE.read_bytes())
        lab.verify(doc)
        totals = {}
        for intent in ("campaign", "saving"):
            count = 0
            for q in lab.QUANTITIES:
                for unit in lab.BUDGETS:
                    self.t = EPOCH
                    self.path = self.home / f"{intent}-{unit}-{q}.db"
                    self.ref = self.act(
                        "start",
                        policy(
                            qty=q,
                            cap=q * unit,
                            intent=intent,
                            step=q * 1000 if intent == "saving" else 0,
                        ),
                    )["watch"]
                    received = set()
                    last = None
                    for i, row in enumerate(doc["rows"]):
                        # The measured totals are real. Observation, consent, deadline
                        # and successful display clocks are synthetic in this test.
                        self.t = EPOCH + (i + 1) * 15000
                        cart = row["carts"][q - 1]
                        quote = self.quote(
                            qty=q,
                            applied=cart["ok"],
                            active=row["coupon"]["public"],
                            total=cart["total"],
                            campaign=row["coupon"]["campaign"],
                            revision=i + 1,
                            end_ms=self.t + 12000,
                        )
                        event = self.act("check", quote)
                        if event["status"] != "candidate":
                            continue
                        # Every selected alert fails once. Reopen SQLite on every call.
                        card = event["card"]
                        self.assertEqual(
                            self.act("receipt", {"card": card, "outcome": "failed"}, 1)[
                                "status"
                            ],
                            "failed",
                        )
                        st = self.act("status")
                        self.assertEqual(
                            (st["confirmed"], st["last_total"]), (len(received), last)
                        )
                        self.t += 100
                        alt = self.act("check", {**quote, "checked_ms": self.t})["card"]
                        self.assertNotEqual(alt["ticket"], card["ticket"])
                        self.assertEqual(self.act("begin", alt)["status"], "ready")
                        shown = self.receipt(alt, self.t)
                        self.assertEqual(
                            self.act("receipt", shown, 3100)["status"], "confirmed"
                        )
                        self.assertEqual(self.act("receipt", shown)["status"], "spent")
                        received.add(i)
                        last = alt["total"]
                    self.assertEqual(received, lab.labels(intent, q, q * unit))
                    self.assertEqual(self.act("status")["confirmed"], len(received))
                    count += len(received)
            totals[intent] = count
        self.assertEqual(totals, {"campaign": 68, "saving": 74})

    def test_consent_and_private_directory(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for bad in (
            {"consent": False},
            {"consent": 1},
            {"until_ms": EPOCH + 3000},
            {"qty": True},
            {"intent": "saving"},
            {"step": 1},
            {"step": 0.0},
            {"sku": "a/b"},
            {"currency": "USD"},
        ):
            path = self.home / "bad.db"
            with self.assertRaises(ValueError):
                w.device(path, "start", policy(**bad), clock=lambda: EPOCH)
            self.assertFalse(path.exists())
        with self.assertRaises(FileExistsError):
            self.act("start", policy())
        link = self.home / "link"
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            w.device(link, "status")
        os.chmod(self.path, 0o644)
        with self.assertRaises(ValueError):
            self.act("status")
        os.chmod(self.path, 0o600)
        os.chmod(self.home, 0o755)
        with self.assertRaises(ValueError):
            self.act("status")

    def test_replay_clock_and_scope(self):
        for bad in (
            {"watch": "other"},
            {"qty": 1},
            {"sku": "P3"},
            {"channel": "app"},
            {"store": "other"},
        ):
            self.assertEqual(self.offer(**bad)["status"], "wrong_watch")
        for bad in (
            {"active": 0},
            {"stock": 1},
            {"total": -1},
            {"applied": "yes"},
            {"checked_ms": False},
            {"extra": 0},
        ):
            with self.assertRaises(ValueError):
                self.offer(**bad)
        self.assertEqual(self.offer(checked_ms=self.t + 1)["status"], "invalid_time")
        self.assertEqual(self.offer(checked_ms=self.t - 1)["status"], "invalid_time")
        self.assertEqual(self.offer(revision=2)["status"], "candidate")
        self.assertEqual(self.offer(revision=2)["status"], "replayed")
        self.t += 1
        self.assertEqual(self.offer(revision=2)["status"], "pending")
        self.assertEqual(self.offer(revision=1)["status"], "replayed")
        self.assertEqual(
            self.offer(revision=3, checked_ms=self.t - 1)["status"], "replayed"
        )
        self.assertEqual(self.act("status", advance=-1)["status"], "clock_rollback")
        self.assertFalse(self.act("status", advance=1)["pending"])
        self.t += 1
        self.assertEqual(self.offer(revision=2)["status"], "replayed")

    def test_no_acceptance_without_display(self):
        card = self.offer()["card"]
        proof = self.receipt(card, self.t)
        self.assertEqual(self.act("receipt", proof)["status"], "not_started")
        self.assertEqual(self.act("begin", {**card, "total": 0})["status"], "spent")
        self.assertEqual(self.act("begin", card)["status"], "ready")
        self.assertEqual(self.act("begin", card)["status"], "spent")
        self.assertEqual(
            self.act("receipt", {**proof, "card": {**card, "sku": "P2"}}, 3000)[
                "status"
            ],
            "spent",
        )
        self.assertEqual(self.act("receipt", proof)["status"], "confirmed")
        self.assertEqual(self.act("receipt", proof)["status"], "spent")
        self.assertEqual(self.act("status")["confirmed"], 1)
        self.t += 1
        self.assertEqual(self.offer(revision=2, total=10000)["status"], "repeat")

    def test_crash_before_and_after_authorization(self):
        event = self.offer()
        self.assertEqual(self.act("resume", advance=1), event)
        self.assertEqual(self.act("resume", advance=1), event)
        self.assertEqual(self.act("begin", event["card"])["status"], "ready")
        self.assertEqual(self.act("resume")["status"], "awaiting_receipt")
        self.assertEqual(self.act("resume", advance=10000)["status"], "empty")
        self.assertEqual(self.act("status")["confirmed"], 0)
        self.assertEqual(self.offer()["status"], "replayed")
        self.assertEqual(self.offer(revision=2)["status"], "candidate")

    def test_higher_revision_can_withdraw_in_same_millisecond(self):
        card = self.offer()["card"]
        withdrawn = self.offer(revision=2, active=False)
        self.assertEqual(withdrawn["retire_ticket"], card["ticket"])
        self.assertEqual(self.act("begin", card)["status"], "spent")
        self.assertFalse(self.act("status")["pending"])

    def test_overlapping_receipt(self):
        card = self.offer()["card"]
        self.act("begin", card)
        proof = self.receipt(card, self.t)
        self.t += 1
        event = self.offer(revision=2, campaign="R2")
        self.assertEqual(event["retire_ticket"], card["ticket"])
        self.assertEqual(self.act("receipt", proof, 3000)["status"], "spent")
        self.assertEqual(self.act("status")["confirmed"], 0)
        self.assertEqual(self.act("begin", event["card"])["status"], "ready")
        self.assertEqual(self.offer(revision=3, stock=False)["status"], "unavailable")
        self.assertEqual(
            self.act("receipt", self.receipt(event["card"], self.t), 3000)["status"],
            "spent",
        )
        self.assertEqual(self.act("status")["confirmed"], 0)

    def test_cancel_after_begin(self):
        card = self.offer()["card"]
        self.act("begin", card)
        proof = self.receipt(card, self.t)
        self.assertEqual(self.act("cancel", advance=-1)["status"], "cancelled")
        self.assertEqual(self.act("receipt", proof, 3500)["status"], "cancelled")
        self.assertEqual(self.offer(revision=2)["status"], "cancelled")
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM seen").fetchone()[0], 0)
            self.assertEqual(
                json.loads(db.execute("SELECT body FROM watch").fetchone()[0]),
                {"stopped": "cancelled"},
            )
        db.close()

    def test_expiry_and_clock_edges(self):
        self.t += 5000
        self.assertEqual(self.offer(checked_ms=EPOCH)["status"], "stale")
        self.assertEqual(self.offer(revision=2, end_ms=self.t + 3000)["status"], "late")
        self.assertEqual(self.offer(revision=3, active=False)["status"], "unavailable")
        self.assertEqual(self.offer(revision=4, applied=False)["status"], "unavailable")
        self.assertEqual(self.offer(revision=5, total=200001)["status"], "over")
        card = self.offer(revision=6, total=200000)["card"]
        self.assertEqual(self.act("begin", card, 5000)["status"], "spent")
        card = self.offer(revision=7, end_ms=self.t + 4000)["card"]
        self.act("begin", card)
        self.assertEqual(
            self.act("receipt", self.receipt(card, self.t), 4000)["status"], "spent"
        )
        self.t = EPOCH + 995000
        card = self.offer(revision=8, end_ms=self.t + 20000)["card"]
        self.act("begin", card)
        self.assertEqual(
            self.act("receipt", self.receipt(card, self.t), 5000)["status"], "expired"
        )
        self.assertEqual(self.act("status")["status"], "expired")

    def test_conflicting_revision(self):
        card = self.offer()["card"]
        self.act("begin", card)
        self.assertEqual(self.offer(total=194001)["status"], "conflict")
        self.assertEqual(
            self.act("receipt", self.receipt(card, self.t), 3000)["status"], "spent"
        )
        self.assertEqual(self.offer()["status"], "replayed")
        self.assertEqual(self.offer(revision=2)["status"], "candidate")

    def test_bad_observations_are_not_views(self):
        for i, (start, stop, now) in enumerate(
            (
                (0, 2999, 3000),
                (-1, 3000, 3000),
                (0, 3001, 3000),
                (0, 3000, 4001),
                (5000, 8000, 8000),
            ),
            1,
        ):
            self.t += 2000
            card = self.offer(revision=i)["card"]
            self.act("begin", card)
            shown = self.receipt(card, self.t + start, stop_ms=self.t + stop)
            self.assertEqual(self.act("receipt", shown, now)["status"], "unverified")
            self.assertEqual(self.act("status")["confirmed"], 0)

    def test_racing_begins_and_receipts(self):
        card = self.offer()["card"]
        with concurrent.futures.ThreadPoolExecutor(4) as workers:
            answers = list(
                workers.map(lambda _: self.act("begin", card)["status"], range(4))
            )
            self.assertCountEqual(answers, ["ready", "spent", "spent", "spent"])
            proof = self.receipt(card, self.t)
            self.t += 3100
            result = list(
                workers.map(lambda _: self.act("receipt", proof)["status"], range(4))
            )
            self.assertCountEqual(result, ["confirmed", "spent", "spent", "spent"])
        self.assertEqual(self.act("status")["confirmed"], 1)

    def test_subprocess_restart(self):
        entry = self.home / "offerwatch_catch_ledger_watch.py"
        entry.write_bytes(Path(w.__file__).read_bytes())

        def cli(*args, raw=b"", bad=False):
            out = subprocess.run(
                [sys.executable, "-I", "-B", entry, *args],
                cwd=self.home,
                input=raw,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(out.returncode, 2 if bad else 0, out.stderr)
            if bad:
                self.assertFalse(out.stdout)
                self.assertNotIn(b"private-token", out.stderr)
                return None
            return json.loads(out.stdout)

        demo = cli("demo")
        self.assertEqual(
            demo["campaign"], ["confirmed", "repeat", "confirmed", "repeat"]
        )
        self.assertEqual(
            demo["saving"], ["confirmed", "insufficient", "insufficient", "confirmed"]
        )
        self.assertEqual(demo["withdrawn"], "cancelled")
        cfg = self.home / "policy.json"
        cfg.write_text(w.encode(policy(until_ms=time.time_ns() // 1000000 + 60000)))
        token = cli("start", "cli.db", cfg)["watch"]
        quote = self.quote(
            watch=token,
            checked_ms=time.time_ns() // 1000000,
            end_ms=time.time_ns() // 1000000 + 60000,
        )
        event = cli("check", "cli.db", "-", raw=w.encode(quote).encode())
        self.assertEqual(event["status"], "candidate")
        cli(
            "check",
            "cli.db",
            "-",
            raw=b'{"watch":"private-token","watch":"other"}',
            bad=True,
        )
        self.assertEqual(
            cli("begin", "cli.db", "-", raw=w.encode(event["card"]).encode())["status"],
            "ready",
        )
        self.assertTrue(cli("status", "cli.db")["pending"])
        self.assertEqual(cli("cancel", "cli.db")["status"], "cancelled")
        self.assertEqual(cli("status", "cli.db")["status"], "cancelled")

    def test_json_only(self):
        for packet in (
            b'{"x":true,"x":1}',
            b'{"x":NaN}',
            b'{"x":2.5}',
            b"{}" + b" " * 16384,
            b"[]",
        ):
            with self.assertRaises(ValueError):
                w.read(packet)
