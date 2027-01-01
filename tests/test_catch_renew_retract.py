"""Local seller-change replay and independent assertions for the receipt boundary."""

import copy
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_retract as lab
from tools import offerwatch_renew_retract_observer as observer

host, w = lab.host, lab.w
AT, END = lab.CHANGE, lab.FINISH
KEY = lab.KEY


class Local(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.home / "private.db"
        self.request = lab.initial(self.path)
        self.handle = lab.claim(self.path, lab.CHECKED + 1)
        self.assertEqual(self.handle["status"], "claimed")
        self.clock = self.enterContext(lab.virtual())
        self.clock.return_value = AT

    def card(self, handle, revision):
        return {
            "owner": handle["owner"],
            "event": handle["event"],
            "card": {
                "revision": revision,
                "sku": "CL-101",
                "total": 100000,
                "currency": "KRW",
            },
            "times": list(lab.TIMES),
        }

    def new(self):
        self.assertEqual(host.change(self.path, KEY, 25)["status"], "retracted")
        q = lab.act(self.path, AT + 2, "apply", revision=26, docs=lab.RESTORED)
        self.assertEqual(q["status"], "ask")
        self.assertNotEqual(q["ticket"], self.request["ticket"])
        self.assertEqual(
            lab.act(self.path, AT + 3, "quote", cart=lab.cart(q, AT + 3))["status"],
            "ready",
        )
        h = lab.claim(self.path, AT + 4)
        self.assertNotEqual(h["event"], self.handle["event"])
        self.assertEqual(h["message"]["revision"], 26)
        self.clock.return_value = AT + 5
        return h

    def test_abort_before_commit_does_not_cancel(self):
        original = w.local

        @contextmanager
        def interrupt(path, **kw):
            with original(path, **kw) as state:
                yield state
                if not kw.get("readonly"):
                    raise RuntimeError("before SQLite commit")

        with patch.object(w, "local", interrupt), self.assertRaises(RuntimeError):
            host.change(self.path, KEY, 25)
        self.assertTrue(lab.r.show.check(self.path, self.handle))
        self.assertEqual(host.change(self.path, KEY, 25)["status"], "retracted")
        self.assertFalse(lab.r.show.check(self.path, self.handle))

    def test_old_ledger_writers_cannot_publish_lower_revision(self):
        host.change(self.path, KEY, 25)
        with self.assertRaises(sqlite3.IntegrityError):
            lab.r.visit(self.path, lab.OLD)
        self.assertEqual(
            lab.wire(self.path, {"op": "visit", "docs": lab.OLD}), lab.r.HOLD
        )
        with self.assertRaises(sqlite3.IntegrityError):
            w.sync(self.path, lab.OLD[0]["body"])
        with w.local(self.path, readonly=True) as state:
            self.assertTrue(state["active"])
            self.assertIsNone(state["pending"])
            self.assertIsNone(state["ready"])
            self.assertNotIn("display", state)
            self.assertEqual(state["min_revision"], 25)
            self.assertEqual(len(state["rows"]), 3)
            self.assertEqual(state["rows"][-1][0], 24)

    def test_raw_data_must_not_set_the_trusted_version(self):
        for invalid in (True, 0, 1.5, 2**53, "25"):
            with self.assertRaises(ValueError):
                host.change(self.path, KEY, invalid)
        for field, other in enumerate(("Shop", "CL-102", "04524")):
            wrong = list(KEY)
            wrong[field] = other
            with self.assertRaises(ValueError):
                host.change(self.path, wrong, 25)
        for n in (23, 24):
            self.assertEqual(host.change(self.path, KEY, n)["status"], "ignored")
        self.assertTrue(lab.r.show.check(self.path, self.handle))

    def test_failed_parse_still_requires_new_generation(self):
        for bad in (None, [], lab.OLD, lab.BROKEN, lab.RESTORED):
            self.assertEqual(host.apply(self.path, KEY, 25, bad), lab.r.HOLD)
            self.assertEqual(w.inbox(self.path), w.EMPTY)
            self.assertEqual(
                host.apply(self.path, KEY, 24, lab.OLD)["status"], "ignored"
            )
        self.assertEqual(host.apply(self.path, KEY, 25, lab.LATEST)["status"], "skip")
        self.assertEqual(lab.see(self.path, self.handle), "stale")

    def test_unchanged_price_but_stock_gone(self):
        unavailable = [25, lab.ROWS[-1][1], 96000, 4000, False, lab.ROWS[-1][-1]]
        self.assertEqual(
            host.apply(self.path, KEY, 25, lab.docs([unavailable]))["status"], "skip"
        )
        self.assertEqual(w.inbox(self.path), w.EMPTY)
        self.assertFalse(lab.r.show.check(self.path, self.handle))
        self.assertEqual(lab.see(self.path, self.handle), "stale")

    def test_original_cart_time_cannot_pay_for_a_new_request(self):
        self.assertEqual(lab.r.visit(self.path, lab.BROKEN), lab.r.HOLD)
        again = lab.r.visit(self.path, lab.OLD)
        self.assertEqual(again["status"], "ask")
        self.assertNotEqual(again["ticket"], self.request["ticket"])
        self.assertEqual(w.confirm(self.path, lab.cart(again, lab.CHECKED)), lab.r.HOLD)
        self.assertEqual(w.inbox(self.path), w.EMPTY)

    def test_duplicate_release_cannot_end_replacement(self):
        h = self.new()
        self.assertFalse(lab.r.show.release(self.path, self.handle))
        for n in (25, 26, 24, 26):
            self.assertEqual(host.change(self.path, KEY, n)["status"], "ignored")
        self.assertTrue(lab.r.show.check(self.path, h))
        self.assertEqual(
            host.apply(self.path, KEY, 25, lab.LATEST)["status"], "ignored"
        )
        self.assertTrue(lab.r.show.check(self.path, h))
        # An older client using Runner.visit directly can still cause a loss.
        self.assertEqual(lab.r.visit(self.path, lab.LATEST), lab.r.HOLD)
        self.assertEqual(w.inbox(self.path), w.EMPTY)
        self.assertFalse(lab.r.show.check(self.path, h))

    def test_old_cart_and_stale_handle_cannot_close_new_grant(self):
        h = self.new()
        self.assertEqual(
            lab.wire(
                self.path, {"op": "quote", "cart": lab.cart(self.request, lab.CHECKED)}
            ),
            lab.r.HOLD,
        )
        self.assertTrue(lab.r.show.check(self.path, h))
        self.assertEqual(lab.see(self.path, self.handle), "stale")
        self.assertEqual(lab.see(self.path, h, END, lab.TIMES[:3]), "insufficient")
        self.assertEqual(lab.see(self.path, h), "confirmed")
        self.assertEqual(lab.see(self.path, h), "stale")

    def test_misrouting_is_visible_only_if_the_observer_records_identity(self):
        actual = self.card(self.handle, 24)
        h = self.new()
        self.clock.return_value = END
        self.assertEqual(
            observer.seen(self.path, self.handle, actual)["status"], "stale"
        )
        self.assertEqual(observer.seen(self.path, h, actual)["status"], "mismatch")
        moved = self.card(h, 24)
        self.assertEqual(observer.seen(self.path, h, moved)["status"], "mismatch")
        correct = self.card(h, 26)
        for field, value in (
            ("sku", "CL-102"),
            ("currency", "JPY"),
            ("total", 100001),
            ("revision", 26.0),
        ):
            wrong = copy.deepcopy(correct)
            wrong["card"][field] = value
            self.assertEqual(observer.seen(self.path, h, wrong)["status"], "mismatch")
        self.assertEqual(
            observer.seen(self.path, h, {"times": lab.TIMES})["status"], "mismatch"
        )
        self.assertEqual(lab.r.show.receipt(self.path, h["event"]), w.EMPTY)
        # If a trusted observer lies about all tags, even this check is insufficient.
        self.assertEqual(observer.seen(self.path, h, correct)["status"], "confirmed")
        self.assertEqual(observer.seen(self.path, h, correct)["status"], "stale")

    def test_event_is_not_the_owner(self):
        old = self.card(self.handle, 24)
        self.assertTrue(lab.r.show.release(self.path, self.handle))
        next_handle = lab.r.show.claim(self.path, 5000)
        self.assertEqual(self.handle["event"], next_handle["event"])
        self.assertNotEqual(self.handle["owner"], next_handle["owner"])
        self.clock.return_value = END
        self.assertEqual(
            observer.seen(self.path, next_handle, old)["status"], "mismatch"
        )
        self.assertEqual(
            observer.seen(self.path, next_handle, self.card(next_handle, 24))["status"],
            "confirmed",
        )

    def test_historical_receipt_survives_change_but_not_revocation(self):
        self.clock.return_value = END
        ack = lab.r.show.finish(self.path, self.handle, lab.TIMES)
        self.assertEqual(ack["status"], "confirmed")
        host.change(self.path, KEY, 25)
        self.assertEqual(lab.r.show.receipt(self.path, self.handle["event"]), ack)
        self.assertEqual(w.inbox(self.path), w.EMPTY)
        w.revoke(self.path)
        self.assertEqual(lab.r.show.receipt(self.path, self.handle["event"]), w.EMPTY)
        self.assertEqual(
            host.apply(self.path, KEY, 26, lab.RESTORED)["status"], "revoked"
        )
        self.assertEqual(host.change(self.path, KEY, 27)["status"], "revoked")

    def test_false_high_signal_can_suppress_a_real_return(self):
        host.change(self.path, KEY, 900)
        self.clock.return_value = AT + 10
        self.assertEqual(
            host.apply(self.path, KEY, 26, lab.RESTORED)["status"], "ignored"
        )
        self.assertEqual(w.inbox(self.path), w.EMPTY)

    def test_expired_offer_cannot_be_revived_by_release(self):
        self.clock.return_value = self.handle["message"]["until"]
        self.assertEqual(w.inbox(self.path), w.EMPTY)
        self.assertFalse(lab.r.show.release(self.path, self.handle))
        self.assertEqual(lab.r.show.claim(self.path), w.EMPTY)
        self.assertEqual(
            lab.r.show.finish(self.path, self.handle, lab.TIMES)["status"], "stale"
        )

    def test_local_check_does_not_reserve_permission_to_show(self):
        self.assertTrue(lab.r.show.check(self.path, self.handle))
        remembered = self.handle["message"].copy()
        host.change(self.path, KEY, 25)
        self.assertEqual(remembered["total"], 100000)
        self.assertEqual(lab.ROWS[-1][2] + lab.ROWS[-1][3], 100001)
        self.assertFalse(lab.r.show.check(self.path, self.handle))
        self.assertEqual(lab.see(self.path, self.handle), "stale")


class Measurement(unittest.TestCase):
    def test_fixed_results_by_claim_phase(self):
        data = lab.verified()
        for section in ("before", "after"):
            for mode, row in data[section].items():
                with self.subTest(section=section, mode=mode):
                    survives = mode in ("silent", "release", "broken")
                    self.assertEqual(row[1] == "ready", survives)
                    self.assertEqual(row[6] == "confirmed", survives)
                    self.assertEqual(row[7] == "ask", mode == "bad_doc")
                    self.assertEqual(data["late_quote"][mode][1] == "ready", survives)
        self.assertEqual(
            data["after"]["release"][2:6], ["stale", "claimed", "stale", "confirmed"]
        )
        self.assertEqual(
            data["return_26"]["notice"], ["ignored", "stale", "confirmed", 26]
        )

    def test_reject_impossible_interleavings(self):
        cases = lab.verified()["duels"]
        for i, field, value in (
            (0, 2, "claimed"),
            (1, 3, "ask"),
            (3, 4, "claimed"),
            (-1, 6, "confirmed"),
        ):
            v = copy.deepcopy(cases)
            v[i][field] = value
            with self.assertRaises(ValueError):
                lab.check_duels(v)

    def test_replay_two_real_workers(self):
        with tempfile.TemporaryDirectory() as root:
            records = lab.check_duels(lab.duels(Path(root).resolve()))
        self.assertEqual(len(records), 28)
        self.assertEqual(sum(row[4] == "empty" for row in records), 28)
