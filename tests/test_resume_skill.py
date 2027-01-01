"""Display reservation only. No device, account, renderer or network is needed."""

import fcntl
import json
import os
import re
import subprocess
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.offerwatch.scripts import watch

SCRIPT = Path(watch.__file__).resolve()
APPROVAL = ("--approved", "--handoff", "--display-slot")
ENV = {"LANG": "C.UTF-8"}


class DisplaySlot(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / "private test watch"
        self.now = 1900000000

    def command(self, action, *flags):
        command = [sys.executable, "-I", "-B", str(SCRIPT), action, *flags]
        if action != "resume-demo":
            command.extend(["--dir", str(self.root)])
        return command

    def response(self, code, stdout, stderr, expected=0):
        self.assertEqual(code, expected)
        self.assertEqual(len(stderr), 0)
        self.assertEqual(len(stdout.splitlines()), 1)
        self.assertLessEqual(len(stdout), 512)
        # Never print private tickets or raw input documents in test diagnostics.
        self.assertFalse(
            any(
                x in stdout
                for x in (
                    bytes(self.base),
                    b"QUALIFY",
                    b"lab-kr",
                    b"trial",
                    b"buyer",
                    b"shipping_krw",
                )
            )
        )
        result = json.loads(stdout)
        if expected == 2:
            self.assertEqual(result, {"status": "invalid"})
        return result

    def cli(self, action, *flags, data=b"", expected=0):
        p = subprocess.run(
            self.command(action, *flags),
            input=data,
            capture_output=True,
            cwd=self.base,
            env=ENV,
            timeout=15,
            check=False,
        )
        return self.response(p.returncode, p.stdout, p.stderr, expected)

    def setup_cli(self):
        self.cli("sample")
        self.assertEqual(self.cli("start", *APPROVAL), {"status": "active"})
        (self.root / "second.json").replace(self.root / "cart.json")

    def step(self, action, **kw):
        return watch.run(action, self.root, action == "start", lambda: self.now, **kw)

    def update(self, name, **changes):
        watch.write(self.root, name, watch.read(self.root, name) | changes)

    def accept(self, approval_seconds=3600):
        self.step("sample")
        self.update("request", until=self.now + approval_seconds)
        (self.root / "second.json").replace(self.root / "cart.json")
        self.step("start", handoff=True, display=True)
        receipt = self.step("deposit")
        self.assertEqual(
            self.step("ack", recorded=receipt["id"]), {"status": "accepted"}
        )
        self.assertEqual(self.step("status"), {"status": "unclaimed"})
        return receipt["id"]

    def test_enrollment_is_explicit_and_cannot_retrofit(self):
        self.cli("sample")
        self.cli("start", "--approved", "--display-slot", expected=2)
        self.cli("start", "--handoff", "--display-slot", expected=2)
        self.assertFalse((self.root / "state.json").exists())
        self.cli("start", "--approved", "--handoff")
        self.assertEqual(self.cli("start", *APPROVAL), {"status": "exists"})
        self.cli("claim", expected=2)
        self.cli("check", "--display-slot", expected=2)
        self.assertNotIn("display", watch.read(self.root, "state"))

    def test_ack_requires_a_matching_private_receipt(self):
        self.setup_cli()
        self.assertEqual(self.cli("claim"), {"status": "waiting"})
        ready = self.cli("check")
        self.assertEqual(set(ready), {"status", "id", "total_krw", "until"})
        key = ready["id"].encode("ascii")
        self.cli("ack", data=key, expected=2)  # No inbox yet.
        self.assertEqual(
            self.cli("receive", "--defer-ack"), {"status": "stored", "inserted": True}
        )
        self.assertEqual(self.cli("claim"), {"status": "waiting"})
        self.assertEqual(self.cli("status"), {"status": "pending"})
        receipt = watch.read(self.root, "inbox")
        self.assertTrue(receipt == {k: ready[k] for k in ("id", "total_krw", "until")})
        self.update("inbox", id="foreign")
        self.cli("ack", data=key, expected=2)
        self.assertEqual(self.cli("claim"), {"status": "waiting"})
        watch.write(self.root, "inbox", receipt)
        self.assertEqual(self.cli("ack", data=key), {"status": "accepted"})
        self.assertEqual(self.cli("status"), {"status": "unclaimed"})
        self.cli("submitted", data=key, expected=2)
        for name in ("inbox.json", "state.json"):
            self.assertEqual((self.root / name).stat().st_mode & 0o077, 0)

    def test_eight_processes_contend_for_exactly_one_ticket(self):
        self.setup_cli()
        self.assertEqual(self.cli("receive"), {"status": "accepted", "inserted": True})
        with ExitStack() as stack:
            # Hold the same directory lock while starting all eight real CLI processes.
            lock = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                procs = [
                    stack.enter_context(
                        subprocess.Popen(
                            self.command("claim"),
                            cwd=self.base,
                            env=ENV,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                        )
                    )
                    for _ in range(8)
                ]
                self.assertEqual(len({p.pid for p in procs}), 8)
                self.assertTrue(all(p.poll() is None for p in procs))
            finally:
                os.close(lock)
            results = []
            for p in procs:
                stdout, stderr = p.communicate(timeout=15)
                results.append(self.response(p.returncode, stdout, stderr))
        self.assertEqual(results.count({"status": "uncertain"}), 7)
        (winner,) = (r for r in results if r["status"] == "claimed")
        self.assertEqual(set(winner), {"status", "ticket", "total_krw", "until"})
        self.assertTrue(re.fullmatch("[0-9a-f]{32}", winner["ticket"]))
        receipt = watch.read(self.root, "inbox")
        self.assertEqual(
            (winner["total_krw"], winner["until"]), (90000, receipt["until"])
        )
        self.assertNotEqual(winner["ticket"], receipt["id"])
        self.assertEqual(self.cli("status"), {"status": "uncertain"})
        ticket = winner["ticket"].encode("ascii")
        for invalid in (
            receipt["id"].encode("ascii"),
            ticket[:-1],
            ticket + b"\n\n",
            b"G" * 32,
        ):
            self.cli("submitted", data=invalid, expected=2)
        for payload in (ticket + b"\n", ticket):
            self.assertEqual(
                self.cli("submitted", data=payload), {"status": "submitted"}
            )
        self.assertEqual(self.cli("claim"), {"status": "submitted"})
        self.assertEqual(self.cli("status"), {"status": "submitted"})
        self.assertEqual(self.cli("check"), {"status": "repeat"})

    def test_foreign_ticket_never_confirms_another_enrollment(self):
        self.accept()
        first = self.step("claim")
        self.root = self.base / "another"
        self.accept()
        second = self.step("claim")
        with self.assertRaises(ValueError):
            self.step("submitted", recorded=first["ticket"])
        self.assertEqual(self.step("claim"), {"status": "uncertain"})
        self.assertEqual(
            self.step("submitted", recorded=second["ticket"]), {"status": "submitted"}
        )
        with self.assertRaises(ValueError):
            self.step("submitted", recorded=first["ticket"])

    def test_lost_claim_and_replayed_ack_cannot_reopen_slot(self):
        self.setup_cli()
        self.cli("receive")
        key = watch.read(self.root, "inbox")["id"].encode("ascii")
        # Simulate a renderer that lost the response before reading the ticket.
        subprocess.run(
            self.command("claim"),
            cwd=self.base,
            env=ENV,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=15,
            check=True,
        )
        self.assertEqual(self.cli("ack", data=key), {"status": "accepted"})
        self.assertEqual(self.cli("status"), {"status": "uncertain"})
        self.assertEqual(self.cli("claim"), {"status": "uncertain"})
        self.assertEqual(self.cli("receive"), {"status": "repeat"})

    def test_tampering_with_accepted_receipt_or_phase_blocks_claim(self):
        self.setup_cli()
        self.assertEqual(self.cli("receive"), {"status": "accepted", "inserted": True})
        receipt = watch.read(self.root, "inbox")
        for changes in (
            {"total_krw": 89999},
            {"until": receipt["until"] - 1},
            {"extra": 1},
        ):
            watch.write(self.root, "inbox", receipt | changes)
            self.cli("claim", expected=2)
        watch.write(self.root, "inbox", receipt)
        slot = watch.read(self.root, "state")["display"]
        for changed in (
            {"phase": "waiting"},
            {"phase": "invalid"},
            {"phase": "uncertain"},
            {"phase": "submitted", "ticket": "bad"},
            {"receipt": "bad"},
            {"receipt": "0" * 64},
            {"ticket": "1" * 32},
        ):
            self.update("state", display=slot | changed)
            self.cli("claim", expected=2)

    def test_qualifying_cart_must_still_agree_with_the_product(self):
        self.accept()
        self.update("cart", revision=3, item_krw=99000, total_krw=89000)
        self.assertEqual(self.step("claim"), {"status": "need_cart"})
        self.update("cart", revision=4, item_krw=100000, total_krw=90000, stock=0)
        self.assertEqual(self.step("claim"), {"status": "unavailable"})
        self.assertEqual(self.step("status"), {"status": "unclaimed"})
        self.step("stop")
        self.assertEqual(self.step("claim"), {"status": "stopped"})

    def test_current_total_and_first_expiry_bound_survive_repricing(self):
        self.accept()
        original = watch.read(self.root, "inbox")
        self.now += 20
        self.update("cart", revision=3, shipping_krw=1, total_krw=90001)
        self.assertEqual(self.step("claim"), {"status": "above_limit"})
        self.assertEqual(self.step("status"), {"status": "unclaimed"})
        self.update("cart", revision=2, shipping_krw=0, total_krw=90000)
        self.assertEqual(self.step("claim"), {"status": "conflict"})
        self.update("prices", observed=self.now, until=self.now + 120)
        self.update("cart", revision=4)
        self.assertEqual(self.step("claim"), {"status": "need_cart"})
        self.update(
            "cart",
            revision=5,
            observed=self.now,
            until=self.now + 120,
            discount_krw=12000,
            total_krw=88000,
        )
        claim = self.step("claim")
        self.assertEqual(
            (claim["status"], claim["total_krw"], claim["until"]),
            ("claimed", 88000, original["until"]),
        )
        self.assertTrue(watch.read(self.root, "inbox") == original)

    def test_shorter_live_window_stale_and_clock_rollback(self):
        self.accept()
        self.now -= 1
        self.assertEqual(self.step("claim"), {"status": "clock"})
        self.now += 3
        self.update("prices", observed=self.now - 1, until=self.now)
        self.assertEqual(self.step("claim"), {"status": "stale"})
        self.update("prices", observed=self.now, until=self.now + 15)
        self.update("cart", revision=3, observed=self.now, until=self.now + 20)
        self.assertEqual(self.step("claim")["until"], self.now + 15)

    def test_exact_deadlines_and_stop(self):
        self.accept(10)
        self.now += 10
        self.assertEqual(self.step("claim"), {"status": "expired"})
        self.root = self.base / "another"
        self.accept()
        self.now += 120
        self.assertEqual(self.step("claim"), {"status": "stale"})
        self.assertEqual(self.step("stop"), {"status": "stopped"})
        self.assertEqual(self.step("claim"), {"status": "stopped"})
        self.assertEqual(
            self.step("start", handoff=True, display=True), {"status": "exists"}
        )

    def test_stop_after_reservation_prevents_submission_confirmation(self):
        self.accept()
        claim = self.step("claim")
        self.step("stop")
        self.assertEqual(
            self.step("submitted", recorded=claim["ticket"]), {"status": "stopped"}
        )
        self.assertEqual(self.step("status"), {"status": "stopped"})
        self.assertEqual(watch.read(self.root, "state"), {"stopped": True})

    def test_deadline_crossed_while_reservation_becomes_durable(self):
        self.accept()

        def clock():
            phase = watch.read(self.root, "state")["display"]["phase"]
            return self.now + 120 if phase == "uncertain" else self.now

        self.assertEqual(
            watch.run("claim", self.root, clock=clock), {"status": "stale"}
        )
        self.now += 120
        self.assertEqual(self.step("status"), {"status": "uncertain"})
        self.assertEqual(self.step("claim"), {"status": "uncertain"})

    def test_resume_demo_has_no_external_sends_or_private_fields(self):
        self.assertEqual(
            self.cli("resume-demo"),
            {
                "status": "ok",
                "after_restart": "above_limit",
                "authorized_attempts": 1,
                "interrupted": "uncertain",
                "sent": 0,
            },
        )
        self.assertEqual(list(self.base.iterdir()), [])
