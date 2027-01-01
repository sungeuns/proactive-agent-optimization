"""Adversarial observations, restarts and local callback boundaries."""

import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_resume as w
from tools import lantern_latch_pulse_gap_window_resume_cli as cli

p, csv = w.p, w.csv
F = cli.example()
ITEMS = csv.catalog(F["catalog.csv"])
E = 1800000000000
T = E + 3000
ROOT = Path(__file__).resolve().parents[1]
WATCH = F["private.csv"]
BASE = F["applied.csv"]


def allow():
    return True


def pin(raw):
    return p.digest(p.parse(raw))


def make(at=T, prices=BASE, *, sale=None, firm=5000, items=ITEMS, scope=0):
    return w.snapshot(
        "shop", E, items, prices, 5, scope, at, at + firm, sale or at + 20000
    )


def cart(at=T, **updates):
    return {
        "sku": "BOOK",
        "at": at,
        "end": at,
        "stock": True,
        "unit": 95000,
        "fee": 4000,
        "total": 99000,
        "quantity": 1,
        "currency": "KRW",
        "until": at + 5000,
    } | updates


WORKER = """
import sys,os
sys.path.insert(0,sys.argv[1])
from tools import lantern_latch_pulse_gap_window_resume as w
db, clock, quote, action = sys.argv[2:]
w.p.f.now=lambda: int(clock)
def record(cards,cutoff):
    if action == 'before':
        os._exit(17)
    print('recorded',flush=True)
    if action=='after':
        os._exit(19)
    return True
w.deliver(db,w.p.parse(quote.encode()),record,allowed=lambda:True)
"""


@unittest.skipUnless(sys.platform == "linux", "Linux atomic creation")
class Resume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name).resolve() / "watch"
        clock = patch.object(p.f, "now", return_value=E + 500)
        self.now = clock.start()
        self.addCleanup(clock.stop)
        self.enroll()
        self.now.return_value = T
        self.calls = []

    def enroll(self, watch=WATCH):
        return w.enroll(self.db, "shop", E, ITEMS, watch, 5)

    def read(self, raw=None):
        if raw is None:
            raw = make()
        return w.receive(self.db, raw, pin(raw))

    def emit(self, cards, cutoff):
        self.calls.append((cards, cutoff))
        return True

    def deliver(self, q=None, emit=None, allowed=allow):
        return w.deliver(self.db, q or cart(), emit or self.emit, allowed=allowed)[
            "status"
        ]

    def test_totals_outside_window_and_earlier_rise(self):
        after = E + w.HISTORY + 1500
        self.assertEqual(
            p.parse(make(after))["rows"],
            [["BOOK", 99000, [[99000, 101999, E + 2000]]], ["PEN", 102000, []]],
        )
        self.assertEqual(
            p.parse(make(after + 500))["rows"],
            [["BOOK", 99000, []], ["PEN", 102000, []]],
        )
        self.now.return_value = after
        self.assertEqual(self.read(make(after))["status"], "expired")
        self.now.return_value = after + 500
        self.assertEqual(self.read(make(after + 500))["status"], "empty")

    def test_enrollment_and_private_thresholds(self):
        raw = make()
        for cap, time in [(100000, 2000), (100000, 2500), (102000, 100), (98000, 100)]:
            self.db = self.db.with_name(f"{cap}_{time}")
            self.now.return_value = E + time
            self.enroll(f"{csv.WATCH}\nBOOK,{cap},\n".encode())
            self.now.return_value = T
            self.assertEqual(self.read(raw)["status"], "empty")
        self.assertNotIn(b"100000", raw)
        self.assertNotIn(b"private", raw)
        self.assertEqual(
            p.parse(raw)["catalog"], p.digest([[k, *v] for k, v in ITEMS.items()])
        )

    def test_bounds_and_publication(self):
        for data in [
            BASE + b"BOOK,4,3001,97000,1\n",
            BASE.replace(b"PEN,1", b"PEN,2"),
            BASE.replace(b",99000,1", b",99000,0"),
            BASE.replace(b",3,", b",4,"),
        ]:
            with self.assertRaises(ValueError):
                make(prices=data)
        for opts in (
            {"scope": True},
            {"scope": 1},
            {"firm": 5001},
            {"firm": 0},
            {"sale": T},
            {"at": E + 1000},
            {"at": E + csv.core.WEEK - 2000},
        ):
            with self.assertRaises(ValueError):
                make(**opts)
        self.db = self.db.with_name("later")
        with self.assertRaises(ValueError):
            self.enroll((csv.WATCH + "\nBOOK,100000,3000\n").encode())
        self.assertFalse(self.db.exists())

    def test_bad_pin_replay_and_malformed_tails_preserve_pending(self):
        expected = self.read()
        self.assertEqual(self.read(), expected)
        raw = make()
        doc = p.parse(raw)
        self.assertNotEqual(
            pin(raw), p.digest([[k, *v] for k, v in reversed(ITEMS.items())])
        )
        self.now.return_value = T + 10
        with self.assertRaises(ValueError):
            w.receive(self.db, raw, "a" * 64)
        changes = [
            {"width": True},
            {"scope": False},
            {"series": "next"},
            {"epoch": E - 1},
            {"at": T + 11},
            {"format": "v2"},
            {"catalog": "other"},
            {"claim": True},
            {"firm": T + 4000},
            {"rows": doc["rows"][:1]},
            {"rows": doc["rows"][::-1]},
        ]
        for part in (
            [[99001, 101999, E + 2000]],
            [[99000, 101999, E]],
            [[99000, 100000, E + 2000], [100001, 101999, E + 2000]],
            [[99000, 102001, E + 1500]],
        ):
            changes.append({"rows": [["BOOK", 99000, part], doc["rows"][1]]})
        changes.append(
            {"rows": [doc["rows"][0], ["PEN", 102000, [[102000, 102000, True]]]]}
        )
        for bad in [
            p.encode(doc | {"at": T + 1} | d) for d in changes if "firm" not in d
        ] + [
            p.encode(doc | {"firm": T + 4000}),
            make(T - 1),
            make(T + 2, items=dict(reversed(ITEMS.items()))),
            raw + b"\n",
            b'{"width":5,' + raw[1:],
            b" " * (p.LIMIT + 1),
        ]:
            with self.subTest(bad=bad[:90]), self.assertRaises(ValueError):
                self.read(bad)
            self.assertEqual(w.status(self.db), expected)

    def test_absence_cannot_revive(self):
        self.read()
        self.now.return_value = T + 10000
        newer = make(T + 10000, BASE + b"BOOK,4,8500,102000,1\n")
        self.assertEqual(self.read(newer)["status"], "empty")
        self.now.return_value = T + 20000
        with self.assertRaises(ValueError):
            self.read(make(T + 20000))
        self.assertIsNone(w.status(self.db)["pending"])

    def test_claim_identity_republish_and_new_crossing(self):
        self.read()
        self.assertEqual(self.deliver(), "accepted")
        self.assertEqual(self.calls, [((("BOOK", 99000, E + 2000),), T + 1370)])
        self.now.return_value = T + 6000
        below = BASE + b"BOOK,4,8100,98000,1\nBOOK,5,8400,99000,1\n"
        self.assertIsNone(self.read(make(T + 6000, below))["pending"])
        new = below + b"BOOK,6,14100,102000,1\nBOOK,7,14200,99000,1\n"
        self.now.return_value = T + 12000
        self.assertEqual(
            self.read(make(T + 12000, new))["pending"]["origin"], E + 14200
        )
        self.assertEqual(self.deliver(cart(T + 12000)), "accepted")
        with self.assertRaises(ValueError):
            self.read()
        self.assertEqual(self.deliver(), "empty")
        self.assertEqual(len(self.calls), 2)

    def test_deadline_then_new_guarantee(self):
        self.now.return_value = T + 1370
        self.assertEqual(self.read()["status"], "expired")
        self.assertEqual(self.deliver(), "expired")
        self.now.return_value = T + 6000
        self.assertIsNotNone(self.read(make(T + 6000))["pending"])
        self.assertEqual(self.deliver(cart(T + 6000)), "accepted")
        self.assertEqual(len(self.calls), 1)

    def test_cart_and_permission_before_claim(self):
        self.read()
        self.assertEqual(self.deliver(allowed=lambda: 1), "denied")
        for q in [
            cart(currency="USD"),
            cart(quantity=True),
            cart(sku="PEN"),
            cart(T - 1),
            cart(end=T + 1),
            cart(total=1),
        ]:
            with self.assertRaises(ValueError):
                self.deliver(q)
        self.assertEqual(self.deliver(cart(total=98000, fee=3000)), "held")
        self.assertEqual(
            self.deliver(cart(stock=False, quantity=0, total=None, fee=None)), "held"
        )
        self.assertEqual(self.deliver(cart(until=T + w.MARGIN)), "expired")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.deliver(cart(until=T + w.MARGIN + 1)), "accepted")
        self.assertEqual(self.calls[0][-1], T + 1)

    def test_consent_expiry_and_clock(self):
        self.db = self.db.with_name("limited")
        self.now.return_value = E + 100
        self.enroll((csv.WATCH + "\nBOOK,100000,7000\n").encode())
        self.now.return_value = T
        self.assertEqual(self.read()["pending"]["until"], E + 7000)
        self.now.return_value = T - 1
        with self.assertRaises(ValueError):
            self.deliver()
        self.now.return_value = T + 370
        self.assertEqual(self.deliver(), "expired")
        self.now.return_value = T + 6000
        self.assertEqual(self.read(make(T + 6000))["status"], "expired")
        self.assertEqual(self.calls, [])

    def test_end_of_consent_purges_state_before_private_match(self):
        for operation in ("receive", "status", "deliver", "delayed"):
            self.db = self.db.with_name(operation)
            self.now.return_value = E + 500
            self.enroll((csv.WATCH + "\nBOOK,100000,8000\n").encode())
            self.now.return_value = T
            self.read()
            self.now.return_value = E + 8000
            if operation == "receive":
                with patch.object(w.core, "match", side_effect=AssertionError):
                    result = self.read(make(E + 8000))
            elif operation == "status":
                result = w.status(self.db)
            elif operation == "deliver":
                result = w.deliver(self.db, cart(), self.emit, allowed=allow)
            else:
                self.now.return_value = T

                def delayed():
                    self.now.return_value = E + 8000
                    return False

                result = w.deliver(self.db, cart(), self.emit, allowed=delayed)
            self.assertEqual(result, {"status": "expired", "pending": None})
            with p.locked(self.db, w.ROLE) as state:
                self.assertEqual(state, {"expired": True})
            self.now.return_value = E + 100
            self.assertEqual(w.status(self.db), result)
            self.assertEqual(self.deliver(), "expired")
            self.assertEqual(self.read(), result)
            self.assertEqual(w.withdraw(self.db), w.closed())
        self.assertFalse(self.calls)

    def test_no_sale_extension_and_slow_denial(self):
        self.read(make(sale=T + 4000))

        def deny():
            self.now.return_value = T + 370
            return False

        result = w.deliver(self.db, cart(), self.emit, allowed=deny)
        self.assertEqual(result["status"], "expired")
        self.assertIsNone(result["pending"])
        self.now.return_value = T + 6000
        self.assertEqual(self.read(make(T + 6000))["status"], "expired")
        self.assertEqual(self.deliver(cart(T + 6000)), "expired")
        self.assertFalse(self.calls)

    def test_between_locks(self):
        lock = p.locked
        for action in ("withdrawn", "superseded"):
            self.db = self.db.with_name(action)
            self.setUpPending()
            done = []

            @contextmanager
            def swap(*a, done=done, action=action):
                with lock(*a) as state:
                    yield state
                if not done:
                    done.append(1)
                    if action == "withdrawn":
                        w.withdraw(self.db)
                    else:
                        self.now.return_value = T + 1
                        self.read(make(T + 1))

            with patch.object(p, "locked", swap):
                self.assertEqual(self.deliver(), action)
            self.assertIsNone(w.status(self.db)["pending"])
        self.assertFalse(self.calls)

    def setUpPending(self):
        self.now.return_value = E + 100
        self.enroll()
        self.now.return_value = T
        self.read()

    def test_permission_and_deadline_rechecked(self):
        for action in ("deny", "tick", "ambiguous", "exception"):
            self.db = self.db.with_name(action)
            self.setUpPending()
            checks = []

            def authorize(checks=checks, action=action):
                checks.append(1)
                if len(checks) == 2:
                    if action == "deny":
                        return False
                    if action == "tick":
                        self.now.return_value = T + 1370
                return True

            def attempt(*args, action=action):
                self.calls.append(action)
                if action == "exception":
                    raise RuntimeError
                return 1

            if action == "exception":
                with self.assertRaises(RuntimeError):
                    self.deliver(emit=attempt, allowed=authorize)
            else:
                self.assertEqual(
                    self.deliver(emit=attempt, allowed=authorize), "uncertain"
                )
            self.assertEqual(len(checks), 2)
            self.assertEqual(w.status(self.db)["outcome"], "uncertain")
            self.assertEqual(self.deliver(), "empty")
        self.assertEqual(self.calls, ["ambiguous", "exception"])

    def worker(self, action):
        return subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "-c",
                WORKER,
                str(ROOT),
                str(self.db),
                str(T),
                p.encode(cart()).decode(),
                action,
            ],
            stdout=subprocess.PIPE,
        )

    def test_abrupt_exit(self):
        for action, code, record in [("before", 17, b""), ("after", 19, b"recorded\n")]:
            self.db = self.db.with_name(action)
            self.setUpPending()
            with self.worker(action) as child:
                self.assertEqual(child.communicate(timeout=10)[0], record)
                self.assertEqual(child.returncode, code)
            self.assertEqual(w.status(self.db)["outcome"], "uncertain")
            self.assertEqual(self.deliver(), "empty")
            self.now.return_value = T + 5001
            self.assertIsNone(self.read(make(T + 5001))["pending"])
            self.assertFalse(self.calls)

    def test_concurrent_workers(self):
        self.read()
        children = [self.worker("pass") for _ in range(8)]
        records = []
        for child in children:
            with child:
                records.append(child.communicate(timeout=20)[0])
                self.assertEqual(child.returncode, 0)
        self.assertEqual(b"".join(records), b"recorded\n")
        self.assertEqual(w.status(self.db)["outcome"], "accepted")

    def test_private_mode_and_irreversible_withdraw(self):
        self.read()
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        os.chmod(self.db, 0o640)
        with self.assertRaises(ValueError):
            self.deliver()
        os.chmod(self.db, 0o600)
        self.now.return_value = E
        self.assertEqual(w.withdraw(self.db), w.closed())
        self.assertEqual(self.read(), w.closed())
        self.assertEqual(self.deliver(), "withdrawn")
        self.assertEqual(w.withdraw(self.db), w.closed())
        with self.assertRaises(FileExistsError):
            self.enroll()
        with p.locked(self.db, w.ROLE) as s:
            self.assertEqual(s, {"closed": True})
        self.assertEqual(self.calls, [])
