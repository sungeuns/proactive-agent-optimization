"""Contract tests for the local Bell reader. Use a synthetic store and private test folders."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tests.test_unsignalled_live import Guest
from tools import bell as b
from tools import bell_kit

START = 1_800_000_000_000
POLICY = {
    "origin": b.c.LAB,
    "item": [11, "LEAD-B", 100000],
    "until": START // 1000 + 200,
    "budget": 8,
    "interval": 2,
}


def event(at, **overrides):
    return {
        "origin": b.c.LAB,
        "product": [11, "LEAD-B"],
        "ready": at,
        "expires": at + 59000,
    } | overrides


def line(data):
    return b.c.compact(data) + b"\n"


class Bell(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / "watch"
        self.stamp = START
        self.guest = Guest()
        self.enterContext(patch.object(b, "now", lambda: self.stamp))

    def start(self, twice=False, **changes):
        return b.begin(self.folder, POLICY | changes, twice)

    def tick(self, action="visit", msg=None):
        return b.tick(self.folder, action, msg, lambda _: self.guest)

    def hear(self, **fields):
        return self.tick("hear", event(self.stamp, **fields))

    def baseline(self, twice=False, **changes):
        self.start(twice, **changes)
        reply = self.tick()
        self.assertEqual(reply["alerts"], [])
        self.assertEqual(reply["values"][-1], 97500 + self.guest.amount)
        self.assertEqual(reply["spent"], 1)
        self.assertEqual(
            [c[0] for c in self.guest.calls],
            [b.c.API + ep for ep in ("cart", "cart/update-customer", "cart/add-item")],
        )
        self.stamp += 2000

    def cli(self, action, data=b"", *flags, code=0):
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch.object(sys, "argv", ["bell", action, str(self.folder), *flags]),
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))),
            patch.object(b.c, "HTTPS", return_value=self.guest),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            if code:
                with self.assertRaises(SystemExit) as exc:
                    b.main()
                self.assertEqual(exc.exception.code, code)
                self.assertNotIn("private-secret", err.getvalue())
            else:
                b.main()
        return [json.loads(s) for s in out.getvalue().splitlines()]

    def test_policy_and_consent_before_any_request(self):
        for changes in (
            {"until": START // 1000},
            {"until": START // 1000 + 86401},
            {"interval": 0},
            {"interval": 3601},
            {"interval": True},
            {"budget": 0},
            {"budget": 101},
            {"budget": True},
            {"item": [11, "LEAD-B", False]},
            {"origin": "http://offerwatch.invalid"},
            {"token": "private-secret"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.start(**changes)
            self.assertFalse(self.folder.exists())
        self.assertEqual(self.cli("start", line(POLICY), code=2), [])
        self.assertFalse(self.folder.exists())
        self.assertEqual(
            self.cli("start", line(POLICY), "--guest-cart", "--twice"),
            [{"active": True, "limit": 2}],
        )
        self.stamp = POLICY["until"] * 1000
        with self.assertRaises(ValueError):
            self.tick()
        self.assertFalse(self.guest.calls)

    def test_scope_and_exact_expiry(self):
        self.baseline()
        now = self.stamp
        for changes in (
            {"origin": "https://other.invalid"},
            {"product": [12, "LEAD-B"]},
            {"product": [11, "lead-b"]},
            {"ready": now + 1},
            {"ready": False},
            {"expires": now},
            {"expires": now + 90001},
            {"expires": float(now + 1)},
            {"total": True},
            {"total": 0},
            {"total": 10**12},
            {"cap": 1},
            {"product": [11, "LEAD-B", 1]},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.hear(**changes)
        overdue = event(now - 90000, expires=now)
        self.assertEqual(self.tick("hear", overdue)["state"], "expired")
        with self.assertRaises(ValueError):
            self.tick("hear", overdue | {"origin": "https://other.invalid"})
        self.assertEqual(self.hear(expires=now + 90000, total=100001)["state"], "skip")
        self.assertEqual(len(self.guest.calls), 3)

    def test_event_never_establishes_baseline_or_overrides_cart(self):
        self.start()
        self.assertEqual(self.tick("hear", event(START - 1))["state"], "old")
        with self.assertRaises(ValueError):
            self.hear(total=1)
        self.assertEqual(self.tick("recover")["state"], "skip")
        self.assertFalse(self.guest.calls)
        self.tick()
        self.stamp += 2000
        checked = self.hear(total=1)
        self.assertEqual(checked["values"][-1], 101500)
        self.assertEqual(checked["alerts"], [])
        self.assertEqual(self.hear(total=99999)["state"], "old")
        self.assertEqual(self.tick("hear", event(self.stamp - 1))["state"], "old")
        self.assertEqual(len(self.guest.calls), 6)

    def test_wait_can_retry_same_signal_then_one_alert_and_done(self):
        self.baseline()
        self.guest.amount = 2500
        self.stamp -= 1
        msg = event(self.stamp, expires=self.stamp + 2)
        self.assertEqual(self.tick("hear", msg)["state"], "wait")
        self.assertEqual(b.current(self.folder)["seen"], 0)
        self.stamp += 1
        notice = self.tick("hear", msg)["alerts"]
        self.assertEqual(
            notice,
            [
                {
                    "id": 11,
                    "sku": "LEAD-B",
                    "total": 100000,
                    "checked": self.stamp,
                    "expires": self.stamp + 1,
                    "number": 1,
                }
            ],
        )
        self.assertEqual(self.tick("recover")["state"], "done")
        self.assertEqual(len(self.guest.calls), 6)

    def test_initially_low_and_reentry_require_a_confirmed_exit(self):
        self.guest.amount = 2500
        self.baseline(twice=True)
        self.assertEqual(self.hear(total=90000)["state"], "skip")
        self.stamp += 2000
        self.assertEqual(self.hear(total=120000)["alerts"], [])
        self.assertEqual(b.current(self.folder)["history"]["11"][:2], [True, 0])
        for number in (1, 2):
            self.stamp += 2000
            self.guest.amount = 2501
            check = self.tick("recover") if number == 1 else self.hear(total=100001)
            self.assertEqual(check["values"][-1], 100001)
            self.assertEqual(check["alerts"], [])
            self.stamp += 2000
            self.guest.amount = 2500
            result = self.hear(total=1)
            self.assertEqual(result["alerts"][0]["number"], number)
            self.assertEqual(result["alerts"][0]["total"], 100000)
        self.assertEqual(self.tick()["state"], "done")
        self.assertEqual(len(self.guest.calls), 18)

    def test_offline_attempt_debits_budget_without_changing_history(self):
        self.baseline(budget=3)
        before = b.current(self.folder)["history"]
        self.guest.available = False
        with self.assertRaises(OSError):
            self.hear()
        self.assertEqual(b.current(self.folder)["spent"], 2)
        self.assertEqual(b.current(self.folder)["history"], before)
        self.guest.available = True
        self.assertEqual(self.hear()["state"], "old")
        self.stamp += 2000
        self.guest.email = "private-secret"
        with self.assertRaises(ValueError):
            self.hear()
        self.assertEqual(self.tick()["state"], "done")
        self.assertEqual(len(self.guest.calls), 5)
        self.assertNotIn("private-secret", (self.folder / "watch.json").read_text())

    def test_interruption_does_not_restore_spent_or_repeat(self):
        self.baseline()
        msg = event(self.stamp)

        def interrupt():
            raise KeyboardInterrupt

        self.guest.abort = interrupt
        with self.assertRaises(KeyboardInterrupt):
            self.tick("hear", msg)
        self.guest.abort = None
        self.stamp += 2000
        self.assertEqual(self.tick("hear", msg)["state"], "old")
        self.assertEqual(self.tick()["spent"], 3)

    def test_revoke_after_first_request(self):
        self.baseline()
        self.guest.abort = lambda: b.stop(self.folder)
        with self.assertRaises(ValueError):
            self.hear()
        self.assertEqual(b.memory.current(self.folder), {"stopped": True})
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(len(self.guest.calls), 4)

    def test_expiry_during_last_request_does_not_advance(self):
        self.baseline()
        self.guest.amount = 2500

        def advance():
            if len(self.guest.calls) == 6:
                self.stamp += 1

        self.guest.abort = advance
        with self.assertRaises(ValueError):
            self.hear(expires=self.stamp + 1)
        state = b.current(self.folder)
        self.assertEqual(state["history"]["11"], [False, 0, START])
        self.assertEqual(state["spent"], 2)

    def test_console_expired_then_live_and_duplicate(self):
        self.baseline(twice=True)
        self.guest.amount = 2500
        old = event(self.stamp - 10, expires=self.stamp)
        valid = event(self.stamp)
        rows = self.cli("listen", line(old) + line(valid) + line(valid))
        self.assertEqual([r["state"] for r in rows], ["expired", "checked", "old"])
        self.assertEqual(rows[0]["alerts"], [])
        self.assertEqual(rows[1]["alerts"][0]["total"], 100000)
        self.assertTrue(all(set(row) == {"state", "alerts"} for row in rows))
        self.assertEqual(self.cli("listen"), [])
        self.assertEqual(len(self.guest.calls), 6)

    def test_console_exact_line_limit_and_malformed_framing(self):
        self.baseline()
        good = line(event(self.stamp, total=100001))
        padded = good[:-1].ljust(b.MAX_LINE - 1) + b"\n"
        for bad in (
            b"",
            good[:-1],
            good + good,
            b" " + padded,
            b"\xff\n",
            b"[]\n",
            b'{"x":"private-secret"}\n',
            good[:-2] + b',"total":1}\n',
        ):
            with self.subTest(data=bad[:25]):
                self.assertEqual(self.cli("hear", bad, code=2), [])
        self.assertEqual(self.cli("listen", b"{}\n" + good, code=2), [])
        self.assertEqual(self.cli("hear", padded), [{"state": "skip", "alerts": []}])
        self.assertEqual(len(self.guest.calls), 3)

    def test_publish_omit_and_stop(self):
        policy = {
            "origin": b.c.LAB,
            "product": [11, "LEAD-B"],
            "until": START // 1000 + 180,
            "interval": 5,
            "budget": 1,
            "ttl": 59,
        }
        with patch.object(b.counter, "now", lambda: self.stamp):
            b.counter.begin(self.folder, policy)
            b.counter.sample(self.folder, lambda _: self.guest)
        self.assertEqual(self.cli("publish"), [event(START, total=101500)])
        self.assertEqual(self.cli("publish", b"", "--omit-total"), [event(START)])
        self.stamp += 59000
        self.assertEqual(self.cli("publish", code=2), [])
        b.counter.stop(self.folder)
        with self.assertRaises(ValueError):
            b.publish(self.folder)
        self.assertEqual(len(self.guest.calls), 3)

    def test_withdrawal_after_confirmation_prevents_output(self):
        self.baseline()
        self.guest.amount = 2500
        tick = b.tick

        def withdraw(*args):
            reply = tick(*args)
            self.assertEqual(reply["alerts"][0]["number"], 1)
            b.stop(self.folder)
            return reply

        with patch.object(b, "tick", withdraw):
            self.assertEqual(self.cli("hear", line(event(self.stamp)), code=2), [])
        self.assertEqual(b.memory.current(self.folder), {"stopped": True})

    def test_expiry_before_console_write_prevents_output(self):
        self.baseline()
        self.guest.amount = 2500
        tick = b.tick

        def expire(*args):
            reply = tick(*args)
            self.stamp = reply["alerts"][0]["expires"]
            return reply

        with patch.object(b, "tick", expire):
            self.assertEqual(self.cli("hear", line(event(self.stamp)), code=2), [])
        self.assertEqual(self.tick()["state"], "done")

    def test_clip_to_approval_before_event_deadline(self):
        self.baseline(until=START // 1000 + 3)
        self.guest.amount = 2500
        alert = self.hear()["alerts"][0]
        self.assertEqual(alert["expires"], START + 3000)
        self.stamp = START + 3000
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(len(self.guest.calls), 6)

    def test_shipped_zip_without_network(self):
        kit = self.folder.parent / bell_kit.ZIP.name
        kit.write_bytes(bell_kit.package())
        archive_at_root = bell_kit.ROOT / kit.name
        if archive_at_root.is_file():
            self.assertEqual(archive_at_root.read_bytes(), kit.read_bytes())
        with zipfile.ZipFile(kit) as archive:
            self.assertEqual(
                archive.read("tools/bell.py"), Path(b.__file__).read_bytes()
            )
        demo = json.loads(
            subprocess.check_output(
                [sys.executable, "-IB", kit, "demo"],
                cwd=self.folder.parent,
                stdin=subprocess.DEVNULL,
                timeout=5,
            )
        )
        self.assertEqual(demo, b.demo())
        self.assertEqual(demo["recover"]["alert_at_seconds"], [17, 72])
        self.assertEqual(demo["lost"]["alert_at_seconds"], [17])
