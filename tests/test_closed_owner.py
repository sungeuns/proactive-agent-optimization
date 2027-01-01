"""One exercise, one local consent, independent browser/worker processes."""

import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from examples.companion.owner import Owner

ROOT = Path(__file__).resolve().parents[1]
GOOD = {
    "sku": "UTC",
    "code": "save10",
    "count": 1,
    "currency": "KRW",
    "total": 90000,
    "shipping": 0,
    "tax": 0,
    "discount": 10000,
    "rev": 1,
}


def _worker():
    """Run in a fresh child interpreter, killing it mid-callback when requested."""
    import os
    import time

    path, crash = sys.argv[1:]

    def effect(name):
        with Path(path + ".calls").open("a") as f:
            print(name, file=f)
        if crash == name:
            os._exit(19)

    def quote():
        effect("quote")
        time.sleep(0.06)
        return GOOD

    def notify(timeout):
        effect("notify")
        return 18

    Owner(path).tick(1000, 3000, quote, notify, lambda: 1000)


def child(path, crash="none"):
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            'import runpy; runpy.run_path("tests/test_closed_owner.py")["_worker"]()',
            str(path),
            crash,
        ],
        cwd=ROOT,
        timeout=12,
        check=False,
    ).returncode


class OwnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "sale.sqlite"
        self.owner = Owner(self.path)
        self.calls = []

    def quote(self):
        self.calls.append("quote")
        return GOOD.copy()

    def notify(self, timeout):
        self.calls.append(timeout)
        return 1

    def tick(self, t=1000, **overrides):
        args = {"quote": self.quote, "notify": self.notify, "now": lambda: t}
        return Owner(self.path).tick(1000, 3000, **(args | overrides))

    def test_unapproved_duplicate_restart_and_cancel(self):
        self.assertEqual(self.tick(), {"ok": True, "status": "new"})
        self.assertEqual(self.owner.handle("start")["ok"], False)
        self.assertEqual(self.owner.handle("arm"), self.owner.handle("arm"))
        self.assertEqual(self.tick(999)["status"], "armed")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.tick(), {"ok": True, "status": "sent"})
        self.assertEqual(self.tick(1200)["status"], "sent")
        self.assertEqual(self.owner.handle("arm"), {"ok": False, "status": "sent"})
        self.assertEqual(self.owner.handle("stop"), {"ok": True, "status": "stopped"})
        self.assertEqual(self.owner.handle("stop")["status"], "stopped")
        self.assertEqual(self.owner.handle("arm")["ok"], False)
        self.assertEqual(self.tick()["status"], "stopped")
        self.assertEqual(self.calls, ["quote", 800])

    def test_stop_can_precede_arm_or_tick(self):
        for armed in (True, False):
            self.path = self.base / str(armed)
            user = Owner(self.path)
            if armed:
                user.handle("arm")
            self.assertTrue(user.handle("stop")["ok"])
            self.assertFalse(user.handle("arm")["ok"])
            self.assertEqual(self.tick()["status"], "stopped")
        self.assertEqual(self.calls, [])

    def test_revocation_during_private_read(self):
        self.owner.handle("arm")

        def revoke_and_reply():
            self.calls.append(Owner(self.path).handle("stop"))
            return self.quote()

        self.assertEqual(self.tick(quote=revoke_and_reply)["status"], "stopped")
        self.assertEqual(self.calls, [{"ok": True, "status": "stopped"}, "quote"])

    def test_stop_waits_for_dispatch_before_acknowledging(self):
        entered = threading.Event()
        release = threading.Event()
        stopping = threading.Event()
        self.owner.handle("arm")

        def notify(timeout):
            entered.set()
            if not release.wait(3):
                return 0
            return self.notify(timeout)

        def revoke():
            stopping.set()
            return self.owner.handle("stop")

        with ThreadPoolExecutor(2) as pool:
            tick = pool.submit(self.tick, notify=notify)
            try:
                self.assertTrue(entered.wait(2))
                stop = pool.submit(revoke)
                self.assertTrue(stopping.wait(2))
                with self.assertRaises(TimeoutError):
                    stop.result(timeout=0.05)
            finally:
                release.set()
            self.assertEqual(tick.result()["status"], "sent")
            self.assertEqual(stop.result()["status"], "stopped")
        self.assertEqual(self.tick()["status"], "stopped")
        self.assertEqual(self.calls, ["quote", 800])

    def test_cutoff_and_timeout_follow_reply_clock(self):
        for i, (t, reply, calls) in enumerate(
            [
                (1000, 1001, ["quote", 800]),
                (1001, 2200, ["quote", 560]),
                (2520, 2520, ["quote", 240]),
                (2521, 2521, []),
                (3000, 3000, []),
                (1000, 2521, ["quote"]),
                (1000, 3000, ["quote"]),
                (1000, 999, ["quote"]),
            ]
        ):
            self.path = self.base / str(i)
            self.calls = []
            Owner(self.path).handle("arm")
            result = self.tick(now=iter([t, reply]).__next__)
            self.assertEqual(result["status"], "sent" if len(calls) == 2 else "expired")
            self.assertEqual(self.calls, calls)

    def test_invalid_clock_or_sale(self):
        self.owner.handle("arm")
        for a, b, t in ((-1, 5000, 1), (1, 1, 2), (True, 5000, 2), (0, 5000, 1.1)):
            with self.assertRaises(ValueError):
                self.owner.tick(a, b, self.quote, self.notify, lambda t=t: t)
        self.assertEqual(self.calls, [])

    def test_unexpected_fields_types_and_amounts(self):
        bad = [None, [], GOOD | {"extra": True}]
        for k, v in GOOD.items():
            bad.append({name: val for name, val in GOOD.items() if name != k})
            bad.append(GOOD | {k: "other" if type(v) is str else v + 1})
            if type(v) is int:
                bad.append(GOOD | {k: float(v)})
                bad.append(GOOD | {k: bool(v)})
        for i, value in enumerate(bad):
            self.path = self.base / str(i)
            Owner(self.path).handle("arm")
            self.assertEqual(self.tick(quote=lambda v=value: v)["status"], "declined")
            self.assertEqual(self.tick()["status"], "declined")
        self.assertEqual(self.calls, [])

    def test_ambiguous_callback_outcome_cannot_be_replayed(self):
        def fail(*args):
            raise TimeoutError("ambiguous outcome")

        cases = [{"quote": fail}, {"notify": fail}]
        cases.extend(
            {"notify": lambda _, v=x: v} for x in (None, 0, -1, True, "1", 1.0)
        )
        for i, case in enumerate(cases):
            self.path = self.base / str(i)
            user = Owner(self.path)
            user.handle("arm")
            self.assertEqual(self.tick(**case)["status"], "uncertain")
            self.assertFalse(user.handle("arm")["ok"])
            self.assertEqual(self.tick()["status"], "uncertain")
        self.assertEqual(self.calls, ["quote"] * (len(cases) - 1))

    def test_multiple_processes_claim_only_once(self):
        self.owner.handle("arm")
        with ThreadPoolExecutor(6) as pool:
            self.assertEqual(list(pool.map(child, [self.path] * 6)), [0] * 6)
        self.assertEqual(self.owner.handle("status")["status"], "sent")
        self.assertEqual(Path(str(self.path) + ".calls").read_text(), "quote\nnotify\n")

    def test_process_death_cannot_replay_either_side_effect(self):
        for phase, status in (("quote", "checking"), ("notify", "sending")):
            self.path = self.base / phase
            user = Owner(self.path)
            user.handle("arm")
            self.assertEqual(child(self.path, phase), 19)
            self.assertEqual(self.tick()["status"], status)
            self.assertFalse(user.handle("arm")["ok"])
            self.assertEqual(self.tick(3000)["status"], "uncertain")
            self.assertEqual(self.tick()["status"], "uncertain")
            self.assertEqual(self.calls, [])
            self.assertEqual(
                Path(str(self.path) + ".calls").read_text(),
                "quote\n" if phase == "quote" else "quote\nnotify\n",
            )
