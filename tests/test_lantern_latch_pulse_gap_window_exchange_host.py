"""Offline interop with the real local watch. A candidate never emits a card."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_exchange as x
from tools import lantern_latch_pulse_gap_window_recheck as r

w, p = r.w, r.p
E = x.E
CAP = 100000


def backup(role):
    return role == "backup"


@unittest.skipUnless(
    sys.platform == "linux" and shutil.which("go") and shutil.which("node"),
    "Offline Linux integration needs Go and Node.js",
)
class ExchangeHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        cls.seller = x.build(build.name)

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.db = Path(home.name).resolve() / "private.db"
        clock = patch.object(p.f, "now", return_value=E + 500)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.shop = x.sample()
        self.items = {k: (a, b) for k, a, b in self.shop["catalog"]}
        private = f"{w.csv.WATCH}\nBOOK,{CAP},\n".encode()
        w.enroll(self.db, "shop", E, self.items, private, 5)
        self.attempts = []

    def return_ticket(self, when):
        rows = [w.csv.CHANGES]
        revisions = {}
        firm = when + 5000
        for sku, offset, price in self.shop["ledger"]:
            if E + offset <= when:
                revisions[sku] = revisions.get(sku, 0) + 1
                rows.append(f"{sku},{revisions[sku]},{offset},{price},1")
            else:
                firm = min(firm, E + offset)
        raw = r.notice(
            "shop",
            E,
            self.items,
            "\n".join(rows).encode(),
            5,
            0,
            when,
            firm,
            self.shop["sale"],
        )
        self.clock.return_value = when
        self.assertEqual(
            r.remember(self.db, raw, x.digest(raw), unavailable=True),
            {"status": "remembered"},
        )
        at = self.shop["at"]
        self.clock.return_value = at
        self.ticket = r.request(self.db, at, allowed=lambda: True, ready=backup)
        self.assertEqual(self.ticket["status"], "refresh")
        self.assertEqual(
            r.request(self.db, at, allowed=lambda: True, ready=backup),
            {"status": "consumed"},
        )

    def observe(self, cap=CAP):
        self.clock.return_value = self.shop["at"]
        # Reference bytes are fixed independently of the seller under test.
        trusted = x.original(self.shop)
        self.pin = x.digest(trusted)
        (raw,) = x.run([self.seller], [self.shop])
        self.assertEqual(raw, trusted)
        with p.locked(self.db, w.ROLE) as state:
            keys = ("at", "seen", "sale", "claimed")
            prior = {k: state[k] for k in keys} if state["at"] else None
        call = x.client(self.shop, raw, cap=cap, pin=self.pin, prior=prior)
        (answer,) = x.run(["node", x.EXAMPLE / "check.cjs", "read"], [call])
        self.diagnostic = p.parse(answer)
        self.host = w.receive(self.db, raw, self.pin)
        self.decision = {k: self.host[k] for k in ("status", "pending")}
        if cap == CAP:
            self.assertEqual(p.encode(self.decision), p.encode(self.diagnostic))
        return self.host["status"]

    def submit(self, *, permitted=True, **changes):
        if self.diagnostic != self.decision or self.decision["status"] != "pending":
            return "silent"
        at = self.shop["at"]
        cart = {
            "at": at,
            "end": at,
            "until": at + 5000,
            "sku": "BOOK",
            "currency": "KRW",
            "quantity": 1,
            "unit": 96000,
            "fee": 4000,
            "total": CAP,
            "stock": True,
        } | changes

        def simulate(role, cards, cutoff):
            self.assertLess(p.f.now(), cutoff)
            self.attempts.append((role, cards))
            return True

        return r.deliver(
            self.db,
            self.ticket,
            cart,
            pin=self.pin,
            allowed=lambda key: permitted and key == self.pin,
            ready=backup,
            emit=simulate,
        )["status"]

    def test_cart_authority_and_durable_single_claim(self):
        self.return_ticket(E + 2000)
        self.assertEqual(self.observe(), "pending")
        self.assertEqual(self.submit(fee=4001, total=CAP + 1), "held")
        self.assertEqual(
            self.submit(stock=False, quantity=0, fee=None, total=None), "held"
        )
        self.assertEqual(self.submit(permitted=False), "denied")
        self.assertFalse(self.attempts)
        self.assertEqual(self.submit(), "accepted")
        self.assertEqual(self.submit(), "empty")
        self.shop.update(at=E + 8200, firm=E + 13200)
        self.assertEqual(self.observe(), "empty")
        self.assertEqual(self.host["claimed"], E + 2000)
        self.assertEqual(self.attempts, [("backup", (("BOOK", CAP, E + 2000),))])

    def test_expired_entry_needs_a_new_crossing_despite_same_total(self):
        self.shop.update(sale=E + 14000)
        self.return_ticket(E + 2000)
        self.assertEqual(self.observe(), "pending")
        first = self.host["pending"]
        self.shop.update(at=E + 15000, firm=E + 20000, sale=E + 60000)
        self.assertEqual(self.observe(), "expired")
        self.assertEqual(self.submit(), "silent")
        self.shop["ledger"].extend([["BOOK", 21100, CAP + 1], ["BOOK", 21200, CAP]])
        self.shop.update(at=E + 27000, firm=E + 32000)
        self.return_ticket(E + 21200)
        self.assertEqual(self.observe(), "pending")
        second = self.host["pending"]
        self.assertEqual(first["total"], second["total"])
        self.assertEqual(first["origin"], E + 2000)
        history = x.paths(self.shop)["BOOK"]
        self.assertEqual(second["origin"], x.entry(history, CAP, self.shop["at"]))
        self.assertEqual(self.submit(), "accepted")
        self.assertEqual(self.attempts, [("backup", (("BOOK", CAP, E + 21200),))])

    def test_disagreement_holds_and_withdrawal_stops_even_matching_advice(self):
        self.return_ticket(E + 2000)
        self.assertEqual(self.observe(cap=CAP - 1), "pending")
        self.assertEqual(self.diagnostic["status"], "empty")
        self.assertEqual(self.submit(), "silent")
        self.shop.update(at=E + 8200, firm=E + 13200)
        self.assertEqual(self.observe(), "pending")
        w.withdraw(self.db)
        self.assertEqual(self.submit(), "withdrawn")
        self.assertFalse(self.attempts)

    def test_newer_observation_supersedes_matching_advice_before_handoff(self):
        self.return_ticket(E + 2000)
        self.assertEqual(self.observe(), "pending")
        newer = dict(self.shop, at=E + 8200, firm=E + 13200)
        pin = x.digest(x.original(newer))
        (raw,) = x.run([self.seller], [newer])
        self.clock.return_value = newer["at"]
        self.assertEqual(w.receive(self.db, raw, pin)["status"], "pending")
        self.assertEqual(self.submit(), "superseded")
        self.assertFalse(self.attempts)

    def test_margin_equality_stops_submission_after_the_snapshot(self):
        self.return_ticket(E + 2000)
        self.assertEqual(self.observe(), "pending")
        self.clock.return_value = self.shop["firm"] - w.MARGIN
        self.assertEqual(self.submit(), "expired")
        self.assertFalse(self.attempts)
