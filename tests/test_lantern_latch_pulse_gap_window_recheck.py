"""A reminder must never act as a price, authority, or retry guarantee."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_window_resume_kit as kit
from tools import lantern_latch_pulse_gap_window_recheck as r
from tools import lantern_latch_pulse_gap_window_resume_cli as cli

w, p = r.w, r.p
files = cli.example()
names = w.csv.catalog(files["catalog.csv"])
ledger = files["applied.csv"]
E = 1800000000000
T = E + 2000
R = T + 5010
SALE = T + 60000
args = ("shop", E, names, ledger, 5, 0)


def issued(*, firm=5000, sale=SALE):
    return r.notice(*args, T, T + firm, sale)


def token(raw):
    return p.digest(p.parse(raw))


def yes(*_):
    return True


def quote(at):
    return {
        "sku": "BOOK",
        "quantity": 1,
        "currency": "KRW",
        "stock": True,
        "fee": 4000,
        "unit": 95000,
        "total": 99000,
        "at": at,
        "end": at,
        "until": at + 5000,
    }


@unittest.skipUnless(sys.platform == "linux", "Local Linux watch")
class Watch(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.home = Path(private.name).resolve()
        self.db = self.home / "watch.db"
        wall = patch.object(p.f, "now")
        self.clock = wall.start()
        self.addCleanup(wall.stop)
        self.clock.return_value = E + 100
        self.enroll(self.db)
        self.clock.return_value = T

    def enroll(self, path, cap=100000, stop=""):
        raw = f"{w.csv.WATCH}\nBOOK,{cap},{stop}\n".encode()
        w.enroll(path, "shop", E, names, raw, 5)

    def keep(self, raw=None, offline=True, path=None):
        data = raw or issued()
        return r.remember(path or self.db, data, token(data), unavailable=offline)[
            "status"
        ]

    def ask(self, t=R, allowed=yes, ready=yes, path=None):
        return r.request(path or self.db, t, allowed=allowed, ready=ready)

    def observe(self, at):
        data = w.snapshot(*args, at, at + 5000, SALE)
        pin = token(data)
        w.receive(self.db, data, pin)
        return pin

    def test_notice_only_public_exact_simultaneous_downward_edges(self):
        data = issued()
        self.assertEqual(p.parse(data)["items"], ["BOOK"])
        self.assertNotIn(b"99000", data)
        more = ledger + b"PEN,2,2000,98000,1\n"
        raw = r.notice("shop", E, names, more, 5, 0, T, T + 5000, SALE)
        self.assertEqual(p.parse(raw)["items"], ["BOOK", "PEN"])
        self.assertEqual(self.keep(raw), "remembered")
        # No applicable event at an earlier or later time, or with an increase.
        for when in (T - 1, T + 1):
            with self.assertRaises(ValueError):
                r.notice(*args, when, when + 5000, SALE)
        self.assertEqual(w.status(self.db)["at"], 0)
        self.assertIsNone(w.status(self.db)["pending"])

    def test_untrusted_input_never_creates_a_request(self):
        raw = issued()
        for extra in (
            {"scope": False},
            {"unknown": 0},
            {"series": "other"},
            {"epoch": E + 1},
            {"applied": T + 1},
            {"kind": "other"},
            {"width": 1},
            {"items": None},
            {"items": [0]},
            {"items": []},
            {"items": ["MUG"]},
            {"items": ["PEN", "BOOK"]},
            {"items": ["BOOK"] * 2},
            {"firm": T + 5001},
        ):
            with self.assertRaises(ValueError):
                self.keep(p.encode(p.parse(raw) | extra))
        for text, pin in (
            (raw + b" ", token(raw)),
            (raw, "a" * 64),
            (raw[:-1] + b',"scope":0}', token(raw)),
        ):
            with self.assertRaises(ValueError):
                r.remember(self.db, text, pin, unavailable=True)
        with self.assertRaises(ValueError):
            self.keep(offline=1)
        self.clock.return_value = R
        self.assertEqual(self.ask()["status"], "idle")

    def test_public_decision_is_the_same_for_all_private_caps(self):
        attempts = []
        for cap in (98000, 99000, 100000, 102000):
            path = self.home / str(cap)
            self.clock.return_value = E + 100
            self.enroll(path, cap)
            self.clock.return_value = T
            self.assertEqual(self.keep(path=path), "remembered")
            self.clock.return_value = R
            attempts.append(self.ask(path=path))
        self.assertEqual(
            attempts,
            [{"status": "refresh", "scope": 0, "returned_at": R, "until": SALE}] * 4,
        )

    def test_receipt_boundary_and_replay_when_online(self):
        self.clock.return_value = T + 369
        self.assertEqual(self.keep(offline=False), "skipped")
        self.clock.return_value = T + 370
        self.assertEqual(self.keep(), "replay")
        with self.assertRaises(ValueError):
            self.keep(issued(firm=4999))
        self.assertEqual(self.ask(t=T + 370)["status"], "idle")
        self.clock.return_value = E + 100
        path = self.home / "edge"
        self.enroll(path)
        self.clock.return_value = T + 370
        self.assertEqual(self.keep(offline=False, path=path), "remembered")
        self.clock.return_value = R
        self.assertEqual(self.ask(path=path)["status"], "refresh")

    def test_newer_other_and_expired_notice_do_not_extend_or_destroy_live_work(self):
        self.keep()
        self.clock.return_value = R
        for offset, sku in [(1, "PEN"), (2, "BOOK")]:
            data = p.encode(
                p.parse(issued())
                | {
                    "applied": T + offset,
                    "items": [sku],
                    "sale": R if sku == "BOOK" else SALE + 1000,
                }
            )
            self.assertEqual(self.keep(data), "skipped")
        with self.assertRaises(ValueError):
            self.keep()
        self.assertEqual(self.ask()["until"], SALE)

    def test_same_timestamp_or_before_enrollment_has_no_new_entry(self):
        self.keep()
        self.assertEqual(self.ask(t=T)["status"], "idle")
        with self.assertRaises(ValueError):
            self.ask(t=T + 1)
        path = self.home / "later"
        self.enroll(path)
        self.assertEqual(self.keep(path=path), "skipped")
        self.clock.return_value = R
        self.assertEqual(self.ask(path=path)["status"], "idle")

    def test_late_and_consent_are_terminal_at_the_right_boundary(self):
        self.keep()
        self.clock.return_value = SALE - r.LEAD - 1
        self.assertEqual(self.ask()["status"], "refresh")
        self.clock.return_value = SALE - r.LEAD
        self.assertEqual(self.ask(t=R + 1)["status"], "late")
        self.clock.return_value = E + w.core.WEEK
        self.assertEqual(self.ask()["status"], "expired")
        with p.locked(self.db, w.ROLE) as s:
            self.assertEqual(s, {"expired": True})

    def test_ttl_and_slow_callbacks(self):
        self.keep(issued(sale=T + 2 * w.HISTORY))
        self.clock.return_value = R
        self.assertEqual(self.ask(allowed=lambda: 1)["status"], "denied")
        self.assertEqual(self.ask(ready=lambda role: "yes")["status"], "unavailable")
        self.assertEqual(
            self.ask(ready=lambda role: role == "backup")["until"], T + w.HISTORY
        )

        def slow(role):
            self.clock.return_value = T + w.HISTORY - r.LEAD
            return True

        self.clock.return_value = R + 10
        self.assertEqual(self.ask(t=R + 1, ready=slow)["status"], "late")
        self.clock.return_value = E + w.core.WEEK - 1

        def expire():
            self.clock.return_value += 1
            return True

        # A late ticket need not call a consent callback. Another live watch
        # below exercises a callback that crosses consent expiry.
        self.assertEqual(self.ask(t=R + 2, allowed=expire)["status"], "late")
        path = self.home / "prompt"
        self.clock.return_value = E + 100
        self.enroll(path, stop=13000)
        self.clock.return_value = T
        self.keep(path=path)
        self.clock.return_value = R

        def stop():
            self.clock.return_value = E + 13000
            return True

        self.assertEqual(self.ask(path=path, allowed=stop)["status"], "expired")

    def test_duplicate_request_under_race_and_after_restart(self):
        self.keep()
        self.clock.return_value = R
        with ThreadPoolExecutor(8) as pool:
            values = list(pool.map(lambda _: self.ask()["status"], range(20)))
        self.assertEqual(values.count("refresh"), 1)
        self.assertEqual(values.count("consumed"), 19)
        self.clock.return_value = R + 1
        self.assertEqual(self.ask(t=R + 1)["status"], "refresh")
        self.assertEqual(self.ask(t=R)["status"], "consumed")
        w.withdraw(self.db)
        self.assertEqual(self.ask()["status"], "withdrawn")
        with p.locked(self.db, w.ROLE) as s:
            self.assertEqual(s, {"closed": True})

    def test_new_observation_and_original_sale_deadline_at_handoff(self):
        stop = R + r.LEAD + 1
        self.keep(issued(sale=stop))
        self.clock.return_value = R
        ticket = self.ask()
        sent = []

        def submit(role, cards, cutoff):
            sent.append((role, cards, cutoff))
            return True

        def deliver(key, work, cart):
            return r.deliver(
                self.db, work, cart, pin=key, allowed=yes, ready=yes, emit=submit
            )["status"]

        cart = quote(R)
        self.assertEqual(deliver(self.observe(R - 1), ticket, cart), "superseded")
        pin = self.observe(R)
        self.assertEqual(deliver(pin, ticket | {"until": SALE}, cart), "superseded")
        self.assertEqual(deliver("0" * 64, ticket, cart), "superseded")
        self.assertEqual(deliver(pin, ticket, cart), "accepted")
        self.assertEqual(sent, [("primary", (("BOOK", 99000, T),), stop - w.MARGIN)])
        self.assertEqual(cart["until"], R + 5000)
        self.assertEqual(deliver(pin, ticket, cart), "empty")

    def test_loss_consumes_the_crossing_and_reacquisition_does_not_resend(self):
        self.keep()
        self.clock.return_value = R
        first = self.ask()
        pin = self.observe(R)
        result = r.deliver(
            self.db,
            first,
            quote(R),
            pin=pin,
            allowed=yes,
            ready=yes,
            emit=lambda *_: False,
        )
        self.assertEqual(result["status"], "uncertain")
        self.clock.return_value = R + 100
        second = self.ask(t=R + 100)
        pin = self.observe(R + 100)
        for ticket, expected in [(first, "superseded"), (second, "empty")]:
            self.assertEqual(
                r.deliver(
                    self.db,
                    ticket,
                    quote(R + 100),
                    pin=pin,
                    allowed=yes,
                    ready=yes,
                    emit=self.fail,
                )["status"],
                expected,
            )


class Package(unittest.TestCase):
    def test_commands_share_one_db_across_processes(self):
        with tempfile.TemporaryDirectory() as d:
            with ZipFile(io.BytesIO(kit.build())) as z:
                z.extractall(d)
            root = Path(d).resolve() / kit.NAME

            def call(*params, data=b"", hold=False):
                out = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-S",
                        "-B",
                        kit.NAME + ".pyz",
                        *map(str, params),
                    ],
                    input=data,
                    cwd=root,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(out.returncode, 2 if hold else 0)
                return out.stdout

            demo = json.loads(call("recheck-demo"))
            self.assertEqual(demo["requests"], ["refresh", "consumed"])
            self.assertEqual((demo["local_records"], demo["sent"]), (1, False))
            now = p.f.now()
            call(
                "enroll",
                "test.db",
                "shop",
                now - 10000,
                "catalog.csv",
                "private.csv",
                5,
            )
            call("recheck-request", "test.db", now, "allow", "bogus", hold=True)
            call(
                "recheck-remember",
                "test.db",
                "0" * 64,
                "offline",
                data=issued(),
                hold=True,
            )
            epoch = now - 10000
            raw = call(
                "recheck-notice",
                "shop",
                epoch,
                "catalog.csv",
                "applied.csv",
                5,
                0,
                epoch + 2000,
                epoch + 7000,
                epoch + 30000,
            )
            self.assertEqual(
                token(raw),
                p.digest(
                    p.parse(issued()).copy()
                    | {
                        "epoch": epoch,
                        "applied": epoch + 2000,
                        "firm": epoch + 7000,
                        "sale": epoch + 30000,
                    }
                ),
            )
            call("recheck-remember", "test.db", token(raw), "offline", data=raw)
            self.assertEqual(json.loads(call("status", "test.db"))["status"], "empty")
            call("withdraw", "test.db")
            self.assertEqual(
                json.loads(
                    call("recheck-request", "test.db", p.f.now(), "allow", "backup")
                )["status"],
                "withdrawn",
            )
