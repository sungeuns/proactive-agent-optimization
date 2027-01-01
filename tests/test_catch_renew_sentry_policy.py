"""Trusted local display policy. No recorded trial, desktop or store required."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_pocket as pocket
from tools import offerwatch_renew_show as show
from tools.offerwatch_renew_sentry import Sentry, discard

NOW = 100000
KEY = ["PocketLab", "CL-101", "04524"]
CART = [201, 96000, 4000, 100000]


def row(rev=3, at=NOW - 100, unit=96000, fee=4000, available=True, end=NOW + 18000):
    return [rev, at, unit, fee, available, end]


def packet(*args, **kwargs):
    return {"scope": KEY.copy(), "price": row(*args, **kwargs)}


def sentry():
    return Sentry(KEY.copy(), row(), NOW)


class SignalPolicy(unittest.TestCase):
    def test_initial_verification_requires_a_full_second_left(self):
        for initial in (
            row(available=False),
            row(available=1),
            row(at=NOW + 1),
            row(at=NOW - 29001),
            row(end=NOW + 1000),
        ):
            with self.subTest(initial=initial), self.assertRaises(ValueError):
                Sentry(KEY, initial, NOW)
        self.assertTrue(Sentry(KEY, row(end=NOW + 1001), NOW).live(NOW))

    def test_no_mutable_alias_or_extension_by_fresh_revision(self):
        data = packet(end=NOW + 2000)
        s = Sentry(data["scope"], data["price"], NOW)
        data["scope"][2] = "63122"
        data["price"][2] += 1
        update = packet(4, NOW + 5)
        self.assertTrue(s.change(update, NOW + 10))
        update["price"][3] += 1
        self.assertTrue(s.change(packet(4, NOW + 5), NOW + 11))
        self.assertTrue(s.cart(CART, NOW + 1999))
        self.assertFalse(s.live(NOW + 2000))
        self.assertEqual(s.stopped, "time")
        self.assertFalse(s.live(NOW + 1999))

    def test_shorter_limit_age_cap_and_invalid_clock(self):
        s = sentry()
        self.assertTrue(s.change(packet(4, NOW, end=NOW + 33), NOW))
        self.assertTrue(s.live(NOW + 32))
        self.assertFalse(s.live(NOW + 33))
        s = Sentry(KEY, row(at=NOW, end=NOW + 90000), NOW)
        self.assertTrue(s.live(NOW + 30000))
        self.assertFalse(s.live(NOW + 30001))
        for bad in (NOW - 1, True, float(NOW), None):
            with self.subTest(bad=bad):
                s = sentry()
                self.assertFalse(s.live(bad))
                self.assertFalse(s.live(NOW))

    def test_invalid_signal_fails_closed(self):
        for corrupt in (
            None,
            {},
            packet() | {"nonce": "unexpected"},
            packet() | {"scope": ["PocketLab", "CL-101", "63122"]},
            packet() | {"scope": ["PocketLab", "CL-102", "04524"]},
            packet() | {"scope": ["Other", "CL-101", "04524"]},
            packet(4, NOW + 1),
            packet(4, NOW - 2, end=NOW),
            packet(4, NOW - 100),
            packet(5, NOW - 99),
            packet(2, NOW - 99),
            packet(3, NOW - 99),
            packet(unit=95999),
            packet(available=False),
            packet(available=1),
            packet(end=NOW + 17000),
        ):
            with self.subTest(corrupt=corrupt):
                s = sentry()
                self.assertFalse(s.change(corrupt, NOW))
                self.assertEqual(s.stopped, "unknown")
                self.assertFalse(s.cart(CART, NOW + 1))
                self.assertFalse(s.change(packet(4, NOW), NOW + 1))
                self.assertEqual(s.stopped, "unknown")

    def test_newest_read_cannot_roll_back_but_late_event_is_harmless(self):
        s = sentry()
        latest = packet(5, NOW)
        delayed = packet(4, NOW - 25, available=False, end=NOW - 1)
        self.assertTrue(s.change(latest, NOW))
        self.assertTrue(s.change(delayed, NOW + 1))
        self.assertEqual(s.current, latest["price"])
        self.assertTrue(s.change(latest, NOW + 2, latest=True))
        self.assertFalse(s.change(packet(), NOW + 3, latest=True))
        self.assertEqual(s.stopped, "unknown")

    def test_relevant_changes_are_terminal_even_if_followed_by_recovery(self):
        for changes in (
            {"unit": 95000},
            {"fee": 4001},
            {"unit": 95999, "fee": 4001},
            {"available": False},
        ):
            with self.subTest(changes=changes):
                s = sentry()
                self.assertFalse(s.change(packet(4, NOW, **changes), NOW))
                self.assertEqual(s.stopped, "terms")
                self.assertFalse(s.change(packet(5, NOW + 1), NOW + 1))
                self.assertFalse(s.cart(CART, NOW + 2))
                self.assertEqual(s.stopped, "terms")

    def test_all_regions_comparator_stops_on_new_revision_only(self):
        s = sentry()
        self.assertTrue(s.change(packet(), NOW, all_regions=True))
        self.assertTrue(sentry().change(packet(4, NOW), NOW))
        self.assertFalse(s.change(packet(4, NOW), NOW, all_regions=True))
        self.assertEqual(s.stopped, "revision")

    def test_only_complete_exact_integer_cart_is_accepted(self):
        for invalid in (
            [400],
            None,
            CART[:-1],
            CART + [0],
            [201, 95000, 5000, 100000],
            [201, 96000, 4000, 99999],
            [201.0, 96000, 4000, 100000],
            [201, 96000, 4000, "100000"],
        ):
            with self.subTest(invalid=invalid):
                s = sentry()
                self.assertTrue(s.cart(CART.copy(), NOW))
                self.assertFalse(s.cart(invalid, NOW))
                self.assertEqual(s.stopped, "cart")
                self.assertFalse(s.cart(CART, NOW))


def history(n=3):
    rows = [
        "PocketLab,CL-101,04524,1,99700,96000,4000,1,118000",
        "PocketLab,CL-101,04524,2,99800,120000,4000,1,118000",
        "PocketLab,CL-101,04524,3,99900,96000,4000,1,118000",
        "PocketLab,CL-101,04524,4,99950,96000,4000,1,118000",
    ]
    return "\n".join([pocket.postage.HEADER, *rows[:n]])


class DurableDiscard(unittest.TestCase):
    """Each call reopens the private SQLite file. Only the two clocks are stubbed."""

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory).resolve() / "watch"
        self.wall = self.enterContext(patch.object(pocket, "now", return_value=NOW))
        self.tick = self.enterContext(
            patch.object(show, "monotonic", return_value=5000)
        )
        pocket.start(self.path, history(1), 100000, True)
        self.request = pocket.sync(self.path, history())
        self.first = self.claim(self.request)

    def snapshot(self):
        with pocket.local(self.path, readonly=True) as ledger:
            return ledger

    def quote(self, request):
        return {
            "scope": KEY.copy(),
            "ticket": request["ticket"],
            "revision": request["revision"],
            "checked": self.wall.return_value,
            "unit": 96000,
            "fee": 4000,
            "available": True,
            "until": NOW + 18000,
        }

    def claim(self, request):
        self.assertEqual(request["status"], "ask")
        response = pocket.confirm(self.path, self.quote(request))
        self.assertEqual(response["status"], "ready")
        grant = show.claim(self.path)
        self.assertEqual(grant["status"], "claimed")
        return grant

    def test_cancel_reopen_and_resubmit_requires_new_private_check(self):
        before = self.snapshot()
        handle = json.loads(json.dumps(self.first))
        self.assertEqual(show.claim(self.path), {"status": "busy"})
        self.assertTrue(discard(self.path, handle))
        self.assertFalse(discard(self.path, handle))
        self.assertFalse(show.check(self.path, handle))
        self.assertEqual(show.finish(self.path, handle, []), {"status": "stale"})
        self.assertEqual(show.receipt(self.path, handle["event"]), pocket.EMPTY)
        self.assertEqual(show.claim(self.path), pocket.EMPTY)
        before.pop("display")
        before["ready"] = None
        self.assertEqual(self.snapshot(), before)
        new_request = pocket.sync(self.path, history())
        self.assertNotEqual(new_request["ticket"], self.request["ticket"])
        self.assertEqual(pocket.sync(self.path, history()), new_request)
        with self.assertRaises(ValueError):
            pocket.confirm(self.path, self.quote(self.request))
        self.assertEqual(pocket.inbox(self.path), pocket.EMPTY)
        replacement = self.claim(new_request)
        self.assertNotEqual(replacement["event"], handle["event"])
        self.assertFalse(discard(self.path, handle))
        self.assertTrue(show.check(self.path, replacement))

    def test_new_process_cancels_and_another_restarts_without_a_grant(self):
        script = """
import json, sys
from tools import offerwatch_renew_pocket as w
from tools import offerwatch_renew_show as show
from tools.offerwatch_renew_sentry import discard
path, handle, csv, clock = json.load(sys.stdin)
w.now = lambda: clock
show.monotonic = lambda: 5000
print(json.dumps([show.claim(path), discard(path, handle), w.inbox(path),
                  w.sync(path, csv), show.claim(path)]))
"""
        raw = json.dumps([str(self.path), self.first, history(), NOW])
        for expected, cancelled in (("busy", True), ("empty", False)):
            output = subprocess.run(
                [sys.executable, "-B", "-S", "-E", "-c", script],
                input=raw,
                text=True,
                capture_output=True,
                check=True,
                cwd=Path(__file__).resolve().parents[1],
                timeout=10,
            )
            before, retired, inbox, again, after = json.loads(output.stdout)
            self.assertEqual(before, {"status": expected})
            self.assertIs(retired, cancelled)
            self.assertEqual((inbox, after), (pocket.EMPTY, pocket.EMPTY))
            self.assertEqual(again["status"], "ask")
            self.assertNotEqual(again["ticket"], self.request["ticket"])
            self.assertEqual(again, pocket.sync(self.path, history()))
        self.assertEqual(self.snapshot()["anchor"], 1)

    def test_stale_owner_after_lease_change_cannot_retire_another_attempt(self):
        self.wall.return_value += 2600
        self.tick.return_value += 2600
        new = show.claim(self.path)
        self.assertEqual(new["event"], self.first["event"])
        self.assertNotEqual(new["owner"], self.first["owner"])
        self.assertFalse(discard(self.path, self.first))
        self.assertTrue(show.check(self.path, new))
        self.assertTrue(discard(self.path, new))

    def test_new_revision_same_price_protected_before_and_after_verification(self):
        request = pocket.sync(self.path, history(4))
        self.assertFalse(discard(self.path, self.first))
        new = self.claim(request)
        self.assertEqual(new["message"]["revision"], 4)
        self.assertFalse(discard(self.path, self.first))
        self.assertTrue(show.check(self.path, new))

    def test_matching_handle_needs_matching_ledger_binding(self):
        checked_again = dict(self.snapshot()["ready"], checked=NOW + 1)
        for field, value in (
            ("anchor", 2),
            ("scope", ["Other", "CL-101", "04524"]),
            ("ready", checked_again),
        ):
            with self.subTest(field=field):
                with pocket.local(self.path) as d:
                    old = d[field]
                    d[field] = value
                changed = self.snapshot()
                self.assertFalse(discard(self.path, self.first))
                self.assertEqual(self.snapshot(), changed)
                with pocket.local(self.path) as d:
                    d[field] = old
        altered = copy.deepcopy(self.first)
        altered["message"]["total"] = 100000.0
        self.assertFalse(discard(self.path, altered))
        self.assertTrue(discard(self.path, self.first))

    def test_released_grant_cannot_cancel_its_reissued_event(self):
        self.assertTrue(show.release(self.path, self.first))
        self.assertFalse(discard(self.path, self.first))
        renewed = show.claim(self.path)
        self.assertEqual(renewed["event"], self.first["event"])
        self.assertNotEqual(renewed["owner"], self.first["owner"])
        self.assertFalse(discard(self.path, self.first))
        self.assertTrue(discard(self.path, renewed))

    def test_confirmation_is_not_undone(self):
        self.wall.return_value += 1000
        self.tick.return_value += 1000
        proof = list(range(NOW, NOW + 1001, 100))
        receipt = show.finish(self.path, self.first, proof)
        self.assertEqual(receipt["status"], "confirmed")
        self.assertFalse(discard(self.path, self.first))
        self.assertEqual(show.receipt(self.path, self.first["event"]), receipt)
        self.assertEqual(pocket.sync(self.path, history()), {"status": "skip"})

    def test_revocation_while_displaying_is_terminal(self):
        pocket.revoke(self.path)
        self.assertFalse(discard(self.path, self.first))
        self.assertEqual(show.claim(self.path), pocket.EMPTY)
        self.assertEqual(pocket.sync(self.path, history()), {"status": "revoked"})
        self.assertFalse(self.snapshot()["active"])
