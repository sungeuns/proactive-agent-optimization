"""Exercise the local revision and display boundaries on disposable SQLite watches."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

from tools import offerwatch_catch_beacon as b
from tools import offerwatch_catch_beacon_flow as flow

T = 1800000000000
MARKET = {"store": "shop", "sku": "A", "channel": "web", "currency": "KRW"}
POLICY = dict(
    MARKET,
    qty=2,
    consent=True,
    until_ms=T + 120000,
    cap=17500,
    intent="campaign",
    step=0,
)
OFFER = dict(
    MARKET,
    revision=3,
    active=True,
    stock=True,
    code="save",
    campaign="spring",
    kind="fixed_product",
    unit=10000,
    amount=1500,
    minimum=20000,
    limit=0,
    fee=500,
    end_ms=T + 110000,
)
HEAD = b.head(OFFER)
CART = {
    "sku": "A",
    "qty": 2,
    "code": "save",
    "stock": True,
    "applied": True,
    "total": 17500,
}


class Watch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "watch.db"
        self.t = T
        self.act("start", POLICY)
        self.vendor = Mock(spec_set=("head", "offer", "cart"))
        self.vendor.head.return_value = HEAD
        self.vendor.offer.return_value = OFFER
        self.vendor.cart.side_effect = lambda sku, qty, code: self.quote()

    def clock(self):
        return self.t

    def act(self, op, data=None):
        return b.device(self.path, op, data, clock=self.clock)

    def send(self, op, body=None, head=HEAD):
        return self.act(op, b.envelope(head, body))

    def quote(self, **changes):
        return {**CART, "checked_ms": self.t, **changes}

    def check(self, cached=None, mode="head"):
        return flow.check(self.path, self.vendor, cached, mode, clock=self.clock)

    def begin(self, card):
        return flow.begin(self.path, self.vendor, card, clock=self.clock)

    def receipt(self, card, interval=None):
        return flow.receipt(self.path, self.vendor, card, interval, clock=self.clock)

    def test_consent_profile_and_private_file(self):
        for change in (
            {"qty": 5},
            {"qty": True},
            {"consent": 1},
            {"consent": False},
            {"channel": "app"},
            {"currency": "USD"},
            {"until_ms": T + b.ledger.DWELL},
        ):
            p = self.path.with_name("bad.db")
            with self.subTest(change=change), self.assertRaises(ValueError):
                b.device(p, "start", dict(POLICY, **change), clock=self.clock)
            self.assertFalse(p.exists())
        with self.assertRaises(FileExistsError):
            self.act("start", POLICY)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.act("status")

    def test_non_candidate_cache_does_not_hide_new_offer_from_head_mode(self):
        old = dict(MARKET, revision=2, active=False)
        for mode in ("cached", "retry"):
            self.assertEqual(self.check(old, mode), {"status": "unavailable"})
        self.assertFalse(self.vendor.mock_calls)
        candidate = self.check(old)
        self.assertEqual(candidate["card"]["total"], 17500)
        self.vendor.cart.assert_called_once_with("A", 2, "save")
        self.vendor.offer.assert_called_once_with()
        self.assertEqual(self.send("resume"), candidate)
        self.assertEqual(self.check(), {"status": "pending"})
        self.vendor.cart.assert_called_once()
        self.vendor.offer.assert_called_once()

    def test_shared_stale_head_suppresses_refresh_until_it_advances(self):
        old = dict(MARKET, revision=2, active=False)
        self.vendor.head.return_value = b.head(old)
        self.assertEqual(self.check(old), {"status": "unavailable"})
        self.vendor.cart.assert_not_called()
        self.vendor.offer.assert_not_called()
        self.vendor.head.return_value = HEAD
        self.assertEqual(self.check(old)["status"], "candidate")

    def test_body_overtakes_head_and_needs_new_confirmation(self):
        self.vendor.head.side_effect = [dict(HEAD, revision=2), HEAD, HEAD]
        self.assertEqual(self.check()["card"]["revision"], 3)
        self.assertEqual(self.vendor.head.call_count, 3)
        self.vendor.cart.assert_called_once()

    def test_head_ahead_of_body_and_regression_never_quote(self):
        newer = dict(HEAD, revision=4)
        self.vendor.head.return_value = newer
        self.assertEqual(self.check(), {"status": "refresh"})
        self.assertEqual(self.act("status")["revision"], 4)
        self.vendor.head.return_value = HEAD
        self.assertEqual(self.check(OFFER), {"status": "behind"})
        self.assertEqual(self.check(mode="origin"), {"status": "behind"})
        self.vendor.cart.assert_not_called()

    def test_scope_and_invalid_heads_do_not_mutate_the_current_card(self):
        candidate = self.check(OFFER)
        for change in ({"store": "other"}, {"sku": "B"}):
            wrong = dict(HEAD, revision=99, **change)
            self.assertEqual(self.send("guard", head=wrong), {"status": "wrong_scope"})
            self.assertEqual(
                self.send("plan", dict(OFFER, **change)), {"status": "refresh"}
            )
        for change in (
            {"channel": "app"},
            {"currency": "USD"},
            {"revision": True},
            {"revision": 0},
            {"revision": 4.0},
            {"revision": 2**53},
            {"consent": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.send("guard", head=dict(HEAD, **change))
        self.assertEqual(self.send("resume"), candidate)
        self.assertEqual(self.act("status")["revision"], 3)

    def test_conflicting_terms_retire_and_block_even_the_original_until_new_revision(
        self,
    ):
        card = self.check(OFFER)["card"]
        conflict = self.send("plan", dict(OFFER, stock=False))
        self.assertEqual(conflict, {"status": "conflict", "retire": card["ticket"]})
        self.assertEqual(self.send("plan", OFFER), {"status": "conflict"})
        self.assertEqual(self.begin(card), {"status": "conflict"})
        self.vendor.head.return_value = dict(HEAD, revision=4)
        new = self.check(dict(OFFER, revision=4))["card"]
        self.assertNotEqual(new["ticket"], card["ticket"])
        self.assertEqual(self.begin(card), {"status": "spent"})

    def test_head_changes_while_cart_runs(self):
        self.vendor.head.side_effect = [HEAD, dict(HEAD, revision=4)]
        self.assertEqual(self.check(OFFER), {"status": "spent"})
        state = self.act("status")
        self.assertEqual(
            (state["revision"], state["pending"], state["confirmed"]), (4, False, 0)
        )

    def test_prepare_guards_current_card_then_returns_retirement_before_checkout(self):
        held = self.check(OFFER)["card"]
        self.begin(held)
        self.vendor.reset_mock()
        # A displayed card takes precedence even when the selected strategy
        # would discard this cached item without consulting the current head.
        inactive = dict(MARKET, revision=1, active=False)
        for mode in flow.STRATEGIES:
            self.assertEqual(self.check(inactive, mode), {"status": "pending"})
        self.assertEqual(self.vendor.head.call_count, len(flow.STRATEGIES))
        self.vendor.head.return_value = dict(HEAD, revision=4)
        self.assertEqual(
            self.check(inactive, "cached"),
            {"status": "empty", "retire": held["ticket"]},
        )
        self.vendor.offer.assert_not_called()
        self.vendor.cart.assert_not_called()
        self.assertEqual(self.begin(held), {"status": "spent"})
        self.assertEqual(self.check(dict(OFFER, revision=4))["status"], "candidate")

    def test_other_worker_queues_card_between_status_and_plan(self):
        ticket = []

        def on_head():
            task = self.send("plan", OFFER)
            result = self.send("quote", self.quote(request=task["request"]))
            ticket.append(result["card"]["ticket"])
            return dict(HEAD, revision=4)

        self.vendor.head.side_effect = on_head
        result = self.check()
        self.assertEqual(result, {"status": "refresh", "retire": ticket[0]})
        self.vendor.offer.assert_not_called()
        self.vendor.cart.assert_not_called()
        self.assertFalse(self.act("status")["pending"])

    def test_timeout_before_begin_returns_retirement_once_and_defers_retry(self):
        event = self.check(OFFER)
        self.vendor.reset_mock()
        self.t = event["start_before_ms"]
        status = self.check(OFFER)
        self.assertEqual(status["status"], "watching")
        self.assertFalse(status["pending"])
        self.assertEqual(status["retire"], event["card"]["ticket"])
        self.assertFalse(self.vendor.mock_calls)
        self.assertNotIn("retire", self.act("status"))
        self.assertEqual(self.check(OFFER)["status"], "candidate")

    def test_timeout_after_begin_returns_retirement_and_blocks_repeat(self):
        event = self.check(OFFER)
        self.begin(event["card"])
        self.t = event["finish_before_ms"]
        status = self.act("status")
        self.assertEqual(status["retire"], event["card"]["ticket"])
        self.assertFalse(status["pending"])
        self.assertEqual(status["confirmed"], 0)
        self.assertEqual(self.check(OFFER), {"status": "unverified"})

    def test_consent_expiry_retires_even_if_seller_deadline_has_not_passed(self):
        live = dict(OFFER, end_ms=POLICY["until_ms"] + 60000)
        self.t = POLICY["until_ms"] - 4000
        card = self.check(live)["card"]
        self.begin(card)
        self.t = POLICY["until_ms"]
        self.assertEqual(
            self.check(live), {"status": "expired", "retire": card["ticket"]}
        )
        self.assertEqual(self.act("status"), {"status": "expired"})

    def test_head_advances_during_display(self):
        card = self.check(OFFER)["card"]
        self.assertEqual(self.begin(card)["status"], "ready")
        self.t += b.ledger.DWELL
        self.vendor.head.return_value = dict(HEAD, revision=4)
        self.assertEqual(
            self.receipt(card, (T, self.t)),
            {"status": "spent", "retire": card["ticket"]},
        )
        self.assertEqual(self.act("status")["confirmed"], 0)
        self.assertEqual(
            self.send("guard", head=self.vendor.head.return_value), {"status": "empty"}
        )

    def test_quote_mismatch_consumes_only_the_corresponding_request(self):
        for change in (
            {"sku": "B"},
            {"qty": 3},
            {"code": "other"},
            {"total": 17499},
            {"stock": False},
            {"applied": False},
        ):
            request = self.send("plan", OFFER)["request"]
            self.assertEqual(
                self.send("quote", self.quote(request="other")), {"status": "spent"}
            )
            bad = self.quote(request=request, **change)
            self.assertEqual(self.send("quote", bad), {"status": "mismatch"})
            self.assertEqual(
                self.send("quote", self.quote(request=request)), {"status": "spent"}
            )
        self.assertFalse(self.act("status")["pending"])

    def test_deadlines_and_replacement_after_abandoned_cart(self):
        for checked_ms in (T - 1, T + 1):
            request = self.send("plan", OFFER)["request"]
            self.assertEqual(
                self.send("quote", self.quote(request=request, checked_ms=checked_ms)),
                {"status": "stale"},
            )
        request = self.send("plan", OFFER)["request"]
        self.t += b.ledger.FRESH
        self.assertEqual(
            self.send("quote", self.quote(request=request)), {"status": "stale"}
        )
        self.vendor.cart.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.check(OFFER)
        self.t += b.ledger.FRESH - 1
        self.assertEqual(self.check(OFFER), {"status": "in_flight"})
        self.t += 1
        self.vendor.cart.side_effect = None
        self.vendor.cart.return_value = self.quote()
        self.assertEqual(self.check(OFFER)["status"], "candidate")

    def test_late_and_expired_cannot_reopen(self):
        self.t = OFFER["end_ms"] - b.ledger.DWELL
        self.assertEqual(self.check(OFFER), {"status": "late"})
        self.vendor.cart.assert_not_called()
        self.t = POLICY["until_ms"]
        self.assertEqual(self.check(), {"status": "expired"})
        self.t = T
        self.assertEqual(self.check(), {"status": "expired"})

    def test_cancel_during_checkout_and_no_vendor_access_on_next_wake(self):
        def cancel(*args):
            self.act("cancel")
            return self.quote()

        self.vendor.cart.side_effect = cancel
        self.assertEqual(self.check(OFFER), {"status": "cancelled"})
        self.vendor.reset_mock()
        self.assertEqual(self.check(), {"status": "cancelled"})
        self.assertFalse(self.vendor.mock_calls)

    def test_cancellation_after_begin_drops_card_and_denies_receipt(self):
        card = self.check(OFFER)["card"]
        self.begin(card)
        self.assertEqual(
            self.act("cancel"), {"status": "cancelled", "retire": card["ticket"]}
        )
        self.t += b.ledger.DWELL
        self.assertEqual(self.receipt(card, (T, self.t)), {"status": "cancelled"})
        self.assertEqual(self.act("status"), {"status": "cancelled"})

    def test_clock_rollback_retirement_and_block(self):
        card = self.check(OFFER)["card"]
        self.t -= 1
        self.assertEqual(
            self.begin(card), {"status": "clock_rollback", "retire": card["ticket"]}
        )
        self.t += 2
        self.assertEqual(self.check(OFFER), {"status": "unverified"})

    def test_explicit_failure_allows_retry_but_short_display_requires_new_revision(
        self,
    ):
        old = self.check(OFFER)["card"]
        self.assertEqual(self.receipt(old), {"status": "failed"})
        self.t += 1
        new = self.check(OFFER)["card"]
        self.assertNotEqual(old["ticket"], new["ticket"])
        self.assertEqual(self.begin(old), {"status": "spent"})
        self.assertEqual(self.begin(new)["status"], "ready")
        start = self.t
        self.t += b.ledger.DWELL - 1
        self.assertEqual(self.receipt(new, (start, self.t)), {"status": "unverified"})
        self.assertEqual(self.check(OFFER), {"status": "unverified"})
        self.assertEqual(self.act("status")["confirmed"], 0)

    def test_racing_plans_quotes_starts_and_receipts_commit_only_once(self):
        def race(op, body, winner, others):
            barrier = Barrier(4, timeout=10)

            def worker(_):
                barrier.wait()
                return self.send(op, body)

            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(worker, range(4)))
            self.assertCountEqual(
                [row["status"] for row in results], [winner, others, others, others]
            )
            return next(row for row in results if row["status"] == winner)

        task = race("plan", OFFER, "check", "in_flight")
        card = race("quote", self.quote(request=task["request"]), "candidate", "spent")[
            "card"
        ]
        race("begin", card, "ready", "spent")
        self.t += b.ledger.DWELL
        shown = {"card": card, "outcome": "shown", "start_ms": T, "stop_ms": self.t}
        race("receipt", shown, "confirmed", "spent")
        self.assertEqual(self.act("status")["confirmed"], 1)
        self.assertEqual(
            self.send("plan", dict(OFFER, revision=4), dict(HEAD, revision=4)),
            {"status": "repeat"},
        )


class Totals(unittest.TestCase):
    def test_quantity_discount_limits_and_rounding(self):
        self.assertEqual(b.estimate(OFFER, 2), 17500)
        self.assertIsNone(b.estimate(OFFER, 1))
        self.assertEqual(b.estimate(dict(OFFER, limit=1), 2), 19000)
        self.assertEqual(b.estimate(dict(OFFER, kind="percent", amount=20), 2), 16500)
        self.assertEqual(
            b.estimate(dict(OFFER, kind="fixed_cart", amount=22000), 2), 500
        )
        for invalid in (
            {"kind": "percent", "amount": 33, "unit": 10001},
            {"kind": "fixed_cart", "limit": 1},
            {"amount": 10001},
            {"stock": 1},
            {"active": False},
            {"fee": -1},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                b.estimate(dict(OFFER, **invalid), 2)

    def test_step_requires_real_savings_including_fees(self):
        policy = dict(POLICY, intent="saving", step=1000)
        self.assertEqual(b.choose(OFFER, policy, set(), 18499, T), "insufficient")
        self.assertEqual(b.choose(OFFER, policy, set(), 18500, T), "check")
        self.assertEqual(
            b.choose(dict(OFFER, fee=501), policy, set(), 19500, T), "over"
        )
