"""Lost tickets, host assertions, atomic handoff and actual child process interruptions."""

from itertools import count

from optional import catch_renew_recover as lab
from tests.test_catch_renew_delivery import PrivateWatch, cart, d, packet
from tools import offerwatch_renew_recover as r


class LostTicket(PrivateWatch):
    def inspect(self, **changes):
        return r.inspect(self.path, **(self.grant | changes))

    def recover(self, snapshot, **changes):
        opts = self.grant | {
            "snapshot": snapshot,
            "prior_fenced": True,
            "send_revoked": True,
        }
        return r.recover(self.path, **(opts | changes))

    def test_host_must_confirm_consent_fence_and_revocation(self):
        ticket = self.approved_ticket()
        report = self.inspect()
        self.assertEqual(set(report), {"snapshot", "reserved", "attempted"})
        self.assertNotIn(ticket, str(report))
        for field in ("consent", "prior_fenced", "send_revoked"):
            for value in (None, False, 1, "yes"):
                with (
                    self.subTest(field=field, value=value),
                    self.assertRaises(ValueError),
                ):
                    self.recover(report["snapshot"], **{field: value})
                if field == "consent":
                    with self.assertRaises(ValueError):
                        self.inspect(consent=value)
        for invalid in (None, ticket, "0" * 64, 0):
            with self.assertRaises(ValueError):
                self.recover(invalid)
        for field in ("store", "scope"):
            with self.assertRaises(ValueError):
                self.inspect(**{field: "other"})
            with self.assertRaises(ValueError):
                self.recover(report["snapshot"], **{field: "other"})
        self.assertEqual(self.inspect(), report)
        self.once(ticket)

    def test_approval_deadline_and_backwards_clock(self):
        self.reserve()
        self.stamp = 22000
        snapshot = self.inspect()["snapshot"]
        for self.stamp in (21999, 34000, 34001, True):
            with self.assertRaises(ValueError):
                self.inspect()
            with self.assertRaises(ValueError):
                self.recover(snapshot)
        self.stamp = 33999
        self.assertFalse(self.recover(snapshot)["pending"])
        with self.assertRaises(ValueError):
            self.revisit(33979)

    def test_cancel_erases_and_prevents_old_snapshot_from_reviving(self):
        self.reserve()
        snapshot = self.inspect()["snapshot"]
        d.cancel(self.path, **self.base)
        with self.assertRaises(ValueError):
            self.recover(snapshot)
        with self.assertRaises(ValueError):
            self.inspect()

    def test_old_snapshot_does_not_cover_arm_or_attempt(self):
        ticket = self.reserve()
        claim = self.inspect()["snapshot"]
        self.stamp = 20325
        self.arm(ticket)
        with self.assertRaises(ValueError):
            self.recover(claim)
        armed = self.inspect()["snapshot"]
        self.once(ticket)
        with self.assertRaises(ValueError):
            self.recover(armed)
        latest = self.inspect()["snapshot"]
        self.stamp = 24000
        d.status(self.path, **self.base)
        expected = {"pending": False, "blocked": 1, "confirmed": 0}
        self.assertEqual(self.race(lambda: self.recover(latest)), expected)
        with self.assertRaises(ValueError):
            self.finish(ticket)
        self.assertEqual(self.revisit()["check"], [])
        self.assertEqual(self.revisit(at=27000, prior=25000)["check"], [])

    def test_cannot_close_or_consume_replacement_even_at_same_time(self):
        ticket = self.reserve()
        old = self.inspect()["snapshot"]
        self.recover(old)
        replacement = self.claim()["ticket"]
        with self.assertRaises(ValueError):
            self.recover(old)
        self.stamp = 20325
        with self.assertRaises(ValueError):
            self.arm(ticket)
        self.arm(replacement)
        with self.assertRaises(ValueError):
            self.once(ticket)
        self.once(replacement)
        with self.assertRaises(ValueError):
            self.finish(ticket, receipts={})
        self.stamp = 23420
        self.assertEqual(self.finish(replacement)["confirmed"], 1)

    def test_partial_validation_only_releases_for_fresh_check(self):
        self.start(watches=self.watches)
        self.stamp = 20025
        ticket = self.claim(limit=2)["ticket"]
        self.stamp = 20325
        self.arm(ticket)
        self.once(ticket)
        self.stamp = 22000
        self.recover(self.inspect()["snapshot"])
        with self.assertRaises(ValueError):
            self.claim()
        self.assertEqual(self.revisit()["check"], ["B"])
        self.assertEqual(self.recover(self.inspect()["snapshot"])["blocked"], 1)

    def test_cannot_recover_previously_finished_or_idle_ledger(self):
        self.start()
        with self.assertRaises(ValueError):
            self.inspect()
        self.stamp = 20025
        ticket = self.claim()["ticket"]
        snapshot = self.inspect()["snapshot"]
        self.finish(ticket, receipts={})
        with self.assertRaises(ValueError):
            self.recover(snapshot)

    def test_reject_impossible_pending_states(self):
        ticket = self.approved_ticket()
        self.once(ticket)
        with d.ledger._transaction(self.path, **self.base) as (s, _):
            original = s["pending"]
        for change in (
            {"attempts": {"C": 20325}},
            {"attempts": {"A": 20324}},
            {"attempts": {"A": 21101}},
            {"attempts": {"A": True}},
            {"armed": None},
            {"valid": {}},
            {"names": []},
            {"names": ["A", "A"], "limit": 2},
            {"ticket": ""},
            {"read": "broken"},
            {"claimed": 23000},
            {"limit": True},
            {"unexpected": None},
        ):
            self.stamp = 25000
            with d.ledger._transaction(self.path, **self.base) as (s, _):
                s["pending"] = original | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.inspect()

    def test_finished_item_and_blocked_item_preserved_independently(self):
        self.start(watches=self.watches)
        self.stamp = 20025
        ticket = self.claim()["ticket"]
        self.stamp = 20325
        self.arm(ticket)
        self.once(ticket)
        self.stamp = 23420
        self.finish(ticket)
        check = self.fetch(24000)
        self.stamp = check.observed_ms
        next_ticket = self.claim(check, packet(check))["ticket"]
        self.stamp = 24325
        last = self.fetch(24300)
        bill = cart("B")
        bill["bill"]["checked_ms"] = 24100
        d.arm(
            self.path,
            check,
            packet(check),
            last,
            packet(last),
            ticket=next_ticket,
            entries={"B": bill},
            **self.options,
        )
        self.once(next_ticket, "B")
        self.assertEqual(
            self.recover(self.inspect()["snapshot"]),
            {"confirmed": 1, "blocked": 1, "pending": False},
        )
        self.assertEqual(self.revisit(26000)["check"], [])
        self.assertEqual(self.revisit(27000, 25000)["check"], ["A"])

    def test_crash_during_attempt_and_recovery_updates(self):
        for point in ("once_uncommitted", "recover_uncommitted"):
            with self.subTest(point=point):
                lab.trial(point, "BA")

    def test_revision_bound_to_one_ledger_even_same_store_scope_and_clock(self):
        self.reserve()
        original = self.path
        snapshot = self.inspect()["snapshot"]
        self.path = original.with_name("second.db")
        self.reserve()
        with self.assertRaises(ValueError):
            self.recover(snapshot)
        other = self.inspect()["snapshot"]
        self.assertNotEqual(snapshot, other)
        self.recover(other)
        self.path = original
        self.recover(snapshot)

    def test_wrong_ledger_mode_denies_both_actions(self):
        self.reserve()
        snapshot = self.inspect()["snapshot"]
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.inspect()
        with self.assertRaises(ValueError):
            self.recover(snapshot)
        self.path.chmod(0o600)
        self.recover(snapshot)

    def test_cannot_invent_evidence_when_cart_is_held(self):
        ticket = self.reserve()
        self.stamp = 20325
        bill = cart("A")
        bill["bill"]["checked_ms"] = 20019
        self.assertEqual(self.arm(ticket, entries={"A": bill})["A"]["status"], "hold")
        self.assertEqual(self.recover(self.inspect()["snapshot"])["blocked"], 0)
        with self.assertRaises(ValueError):
            self.once(ticket)
        self.assertEqual(self.revisit()["check"], ["A"])

    def test_late_receipt_and_recovery_cannot_both_win(self):
        ticket = self.approved_ticket()
        self.once(ticket)
        snap = self.inspect()["snapshot"]
        self.stamp = 23420
        calls = count()

        def contender():
            return self.recover(snap) if next(calls) == 0 else self.finish(ticket)

        winner = self.race(contender)
        self.assertFalse(winner["pending"])
        self.assertEqual(winner["blocked"] + winner["confirmed"], 1)
        self.assertEqual(d.status(self.path, **self.base), winner)
        self.assertEqual(self.revisit()["check"], [])

    def test_recorded_batch_matches_all_expectations(self):
        recorded = lab.OUTPUT.read_bytes()
        rows = d.w.read(recorded)["trials"]
        self.assertEqual(lab.encode(rows), recorded)
        rows[0]["recheck"] = []
        with self.assertRaises(ValueError):
            lab.encode(rows)
