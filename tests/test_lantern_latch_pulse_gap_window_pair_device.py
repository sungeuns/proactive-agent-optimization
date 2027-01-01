"""One watch shared between authorized screens. No real emitter or user."""

import contextlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_lantern_latch_pulse_gap_window_resume import (
    BASE,
    ITEMS,
    ROOT,
    WATCH,
    E,
    T,
    cart,
    make,
    pin,
)
from tools import lantern_latch_pulse_gap_window_pair as pair

w = pair.watch
p = w.p
RAW = make()
PIN = pin(RAW)
WORKER = """
import os, sys
sys.path.insert(0,sys.argv[1])
from tools import lantern_latch_pulse_gap_window_pair as pair
db,quote,pin,clock,role,mode=sys.argv[2:]
pair.p.f.now=lambda:int(clock)
calls=0
def ready(request):
    global calls
    if request!=role:
        return False
    calls+=1
    if mode=='before' and calls==2:
        os._exit(42)
    return True
def emit(route,cards,cutoff):
    print(route,flush=True)
    if mode=='after':
        os._exit(43)
    return True
pair.deliver(db,pair.p.parse(quote.encode()),pin=pin,allowed=lambda key:key==pin,ready=ready,emit=emit)
"""


@unittest.skipUnless(sys.platform == "linux", "Linux local watch")
class PairDevice(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        clock = patch.object(p.f, "now")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.new("first")

    def new(self, name, watch=WATCH):
        self.db = self.home / name
        self.clock.return_value = E + 100
        w.enroll(self.db, "shop", E, ITEMS, watch, 5)
        self.clock.return_value = T
        self.pending = w.receive(self.db, RAW, PIN)["pending"]
        self.cards = []

    def record(self, role, cards, cutoff):
        self.cards.append((role, cards, cutoff))
        return True

    def send(self, roles=("primary", "backup"), **kw):
        options = {
            "allowed": lambda key: key == PIN,
            "ready": lambda role: role in roles,
            "pin": PIN,
            "emit": self.record,
        }
        return pair.deliver(self.db, kw.pop("quote", cart()), **(options | kw))

    def check(self, status, role=None, **kw):
        self.assertEqual(self.send(**kw), {"status": status, "route": role})

    def test_primary_then_new_price_crossing_on_backup(self):
        self.check("accepted", "primary")
        self.check("empty", roles=["backup"])
        self.assertEqual(
            self.cards, [("primary", (("BOOK", 99000, E + 2000),), T + 1370)]
        )
        self.clock.return_value = T + 6000
        fresh = make(T + 6000)
        self.assertIsNone(w.receive(self.db, fresh, pin(fresh))["pending"])
        self.check("empty", pin=pin(fresh))
        self.clock.return_value = T + 12000
        rising = BASE + b"BOOK,4,14100,102000,1\nBOOK,5,14200,99000,1\n"
        new = make(T + 12000, rising)
        w.receive(self.db, new, pin(new))
        self.check("superseded", allowed=self.fail, ready=self.fail)
        self.check(
            "accepted",
            "backup",
            roles=["backup"],
            quote=cart(T + 12000),
            pin=pin(new),
            allowed=lambda key: key == pin(new),
        )
        self.assertEqual(self.cards[-1][1][0][2], E + 14200)

    def test_per_screen_permission_and_unavailable(self):
        online = {"primary": True, "backup": True}
        permitted = {"primary": False, "backup": False}

        def ready(role):
            return permitted[role] and online[role]

        self.check("unavailable", ready=ready)
        self.check("unavailable", ready=lambda role: 1)
        self.check("denied", allowed=lambda key: 1, ready=self.fail)
        self.assertEqual(w.status(self.db)["pending"], self.pending)
        permitted["backup"] = True
        self.check("accepted", "backup", ready=ready)
        self.assertEqual(len(self.cards), 1)

    def test_reselect_after_claim(self):
        for i, (first, last, expected) in enumerate(
            [
                (["primary"], ["backup"], "backup"),
                (["backup"], ["backup", "primary"], "primary"),
                (["primary"], [], None),
            ]
        ):
            self.new(f"route{i}")
            current = []
            choices = iter((first, last))

            def refresh(key, current=current, choices=choices):
                current[:] = next(choices)
                return key == PIN

            self.check(
                "accepted" if expected else "uncertain",
                expected,
                allowed=refresh,
                ready=current.__contains__,
            )
            self.assertEqual(len(self.cards), int(expected is not None))
            self.check("empty")

    def test_new_host_pin_without_local_observation(self):
        self.check("denied", allowed=lambda key: False)
        self.assertIsNotNone(w.status(self.db)["pending"])
        approvals = iter([True, False])
        self.check("uncertain", allowed=lambda key: next(approvals))
        self.check("empty")
        self.assertFalse(self.cards)
        self.new("late")
        current = [PIN]
        calls = []

        def ready(role):
            calls.append(role)
            if len(calls) == 2:
                current[0] = "0" * 64
            return True

        def bounded(role, cards, until):
            return PIN == current[0] and self.record(role, cards, until)

        self.check(
            "uncertain",
            "primary",
            allowed=lambda k: k == current[0],
            ready=ready,
            emit=bounded,
        )
        self.assertFalse(self.cards)
        self.check("empty")

    def test_cart_cutoff_and_permission_clock(self):
        self.check("held", quote=cart(total=98000, fee=3000))
        self.check("held", quote=cart(stock=False, quantity=0, total=None, fee=None))
        self.check("expired", quote=cart(until=T + w.MARGIN))
        with self.assertRaises(ValueError):
            self.send(quote=cart(currency="USD"))
        self.assertIsNotNone(w.status(self.db)["pending"])
        self.check("accepted", "primary", quote=cart(until=T + w.MARGIN + 1))
        self.assertEqual(self.cards[0][-1], T + 1)
        self.new("late")
        self.clock.return_value = T + 1370
        self.check("expired", allowed=self.fail)
        self.new("slow")

        def slow(role):
            self.clock.return_value = T + 1370
            return True

        self.check("expired", ready=slow)
        self.assertFalse(self.cards)

    def test_consent_terminal_after_host_calls(self):
        self.new("early", b"item,limit_krw,revoke_ms\nBOOK,100000,7000\n")

        def delayed(key):
            self.clock.return_value = E + 7000
            return True

        self.check("expired", allowed=delayed, ready=self.fail)
        with p.locked(self.db, w.ROLE) as state:
            self.assertEqual(state, {"expired": True})
        w.withdraw(self.db)
        self.check("withdrawn", ready=self.fail)
        self.assertFalse(self.cards)

    def test_malformed_authority_never_consumes(self):
        for bad in ["", PIN.upper(), [], False, "a" * 65, None]:
            with self.assertRaises(ValueError):
                self.send(pin=bad)
        for field in ["ready", "allowed", "emit"]:
            with self.assertRaises(ValueError):
                self.send(**{field: False})
        self.check("superseded", pin="0" * 64, allowed=self.fail)
        self.assertEqual(w.status(self.db)["pending"], self.pending)

    def test_supersession_and_withdrawal_between_transactions(self):
        lock = p.locked
        for action in ("superseded", "withdrawn"):
            self.new(action)
            changed = []

            @contextlib.contextmanager
            def shift(*args, action=action, changed=changed):
                with lock(*args) as state:
                    yield state
                if not changed:
                    changed.append(True)
                    if action == "withdrawn":
                        w.withdraw(self.db)
                    else:
                        self.clock.return_value = T + 1
                        raw = make(T + 1)
                        w.receive(self.db, raw, pin(raw))

            with patch.object(p, "locked", shift):
                self.check(action)
            self.assertFalse(self.cards)
            self.assertIsNone(w.status(self.db)["pending"])

    def test_non_receipt_never_resends(self):
        for mode in ["exception", "false", "one"]:
            self.new(mode)

            def ambiguous(*args, mode=mode):
                self.record(*args)
                if mode == "exception":
                    raise RuntimeError("lost")
                return 1 if mode == "one" else False

            if mode == "exception":
                with self.assertRaises(RuntimeError):
                    self.send(emit=ambiguous)
            else:
                self.check("uncertain", "primary", emit=ambiguous)
            self.assertEqual(w.status(self.db)["outcome"], "uncertain")
            self.check("empty", roles=["backup"])
            self.assertEqual(
                w.deliver(self.db, cart(), self.fail, allowed=lambda: True)["status"],
                "empty",
            )
            self.assertEqual(len(self.cards), 1)

    def worker(self, role, mode):
        return subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                "-c",
                WORKER,
                str(ROOT),
                str(self.db),
                p.encode(cart()).decode(),
                PIN,
                str(T),
                role,
                mode,
            ],
            stdout=subprocess.PIPE,
            env={"PATH": os.defpath},
        )

    def test_crashes_before_and_after_callback(self):
        for mode, expected, out in [("before", 42, b""), ("after", 43, b"primary\n")]:
            self.new(mode)
            with self.worker("primary", mode) as worker:
                self.assertEqual(worker.communicate(timeout=10)[0], out)
                self.assertEqual(worker.returncode, expected)
            self.assertEqual(w.status(self.db)["outcome"], "uncertain")
            self.check("empty", roles=["backup"])

    def test_competing_processes(self):
        workers = [self.worker(r, "accept") for r in pair.ROLES * 4]
        attempts = []
        for worker in workers:
            with worker:
                attempts += worker.communicate(timeout=20)[0].splitlines()
                self.assertEqual(worker.returncode, 0)
        self.assertEqual(len(attempts), 1)
        self.assertIn(attempts[0].decode(), pair.ROLES)
        self.assertEqual(w.status(self.db)["outcome"], "accepted")
