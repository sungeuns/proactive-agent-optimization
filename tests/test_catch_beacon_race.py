"""Read-only seller doubles and an independent aggregate from the frozen Woo bills."""

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

from optional import catch_beacon_race as race
from tools import offerwatch_catch_beacon as device
from tools import offerwatch_catch_beacon_retry as retry

T = 1800000000000
SCOPE = {"store": "shop", "channel": "web", "currency": "KRW", "sku": "item"}
POLICY = dict(
    SCOPE, qty=1, cap=9000, step=0, consent=True, intent="campaign", until_ms=T + 60000
)
OFFER = dict(
    SCOPE,
    revision=1,
    active=True,
    stock=True,
    kind="fixed_product",
    amount=1000,
    code="abc",
    unit=10000,
    minimum=0,
    limit=0,
    fee=0,
    campaign="first",
    end_ms=T + 50000,
)
NEXT = dict(OFFER, revision=2, campaign="next", amount=1500)
HEAD = device.head(OFFER)
NEW = device.head(NEXT)
CART = {
    "qty": 1,
    "sku": "item",
    "stock": True,
    "applied": True,
    "total": 9000,
    "code": "abc",
    "checked_ms": T,
}


class Retry(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "db"
        self.t = T
        self.device("start", POLICY)
        self.vendor = Mock(spec_set=("head", "offer", "cart"))
        self.vendor.offer.side_effect = [OFFER, NEXT]
        self.vendor.head.side_effect = [NEW, NEW]
        self.vendor.cart.side_effect = [CART, dict(CART, total=8500)]

    def clock(self):
        return self.t

    def device(self, op, data=None):
        return device.device(self.path, op, data, clock=self.clock)

    def check(self, negative=False):
        return retry.check(
            self.path, self.vendor, recheck_negative=negative, clock=self.clock
        )

    def counts(self, offer, head, cart):
        self.assertEqual(
            tuple(
                getattr(self.vendor, k).call_count for k in ("offer", "head", "cart")
            ),
            (offer, head, cart),
        )

    def test_read_again_after_changed_cart_and_leave_display_to_caller(self):
        event = self.check()
        self.assertEqual(event["status"], "candidate")
        self.assertEqual(
            (event["card"]["campaign"], event["card"]["total"]), ("next", 8500)
        )
        self.counts(2, 2, 2)
        self.assertEqual(self.device("status")["confirmed"], 0)
        self.vendor.head.side_effect = [NEW]
        self.assertEqual(self.check(True), {"status": "pending"})
        self.counts(2, 3, 2)

    def test_continuous_change_is_bounded_and_no_old_card_remains(self):
        self.vendor.head.side_effect = [NEW, dict(NEW, revision=3)]
        self.assertEqual(self.check(True), {"status": "spent"})
        self.counts(2, 2, 2)
        status = self.device("status")
        self.assertEqual((status["revision"], status["pending"]), (3, False))

    def test_second_read_must_not_return_older_offer(self):
        self.vendor.offer.side_effect = [OFFER, OFFER]
        self.assertEqual(self.check(), {"status": "behind"})
        self.counts(2, 1, 1)

    def test_unchanged_negative_stops_after_one_extra_head(self):
        self.vendor.offer.side_effect = [dict(OFFER, fee=1)]
        self.vendor.head.side_effect = [HEAD]
        self.assertEqual(self.check(True), {"status": "over"})
        self.counts(1, 1, 0)

    def test_default_negative_does_not_inspect_head(self):
        self.vendor.offer.side_effect = [dict(SCOPE, revision=1, active=False)]
        self.assertEqual(self.check(), {"status": "unavailable"})
        self.counts(1, 0, 0)

    def test_negative_recheck_flag_is_strictly_boolean(self):
        for value in (1, 0, "false", "true", None):
            with self.subTest(flag=value), self.assertRaises(ValueError):
                self.check(value)
        self.counts(0, 0, 0)

    def test_negative_recheck_propagates_other_workers_expired_ticket(self):
        self.vendor.offer.side_effect = [dict(OFFER, fee=1)]
        first_check = retry.flow.check
        tickets = []

        def interleave(*args, **kwargs):
            result = first_check(*args, **kwargs)
            self.assertEqual(result["status"], "over")
            # A different wake completes checkout while the negative wake waits.
            task = self.device("plan", device.envelope(NEW, NEXT))
            proof = dict(CART, request=task["request"], total=8500)
            event = self.device("quote", device.envelope(NEW, proof))
            tickets.append(event["card"]["ticket"])
            self.t = event["start_before_ms"]
            return result

        with patch.object(retry.flow, "check", interleave):
            result = self.check(True)
        self.assertEqual(result["retire"], tickets[0])
        self.assertFalse(result["pending"])
        self.counts(1, 0, 0)
        self.assertNotIn("retire", self.device("status"))

    def test_consent_expires_before_negative_recheck(self):
        self.vendor.offer.side_effect = [dict(OFFER, fee=1)]
        times = iter((T, T, POLICY["until_ms"]))
        result = retry.check(
            self.path, self.vendor, recheck_negative=True, clock=lambda: next(times)
        )
        self.assertEqual(result, {"status": "expired"})
        self.counts(1, 0, 0)

    def test_recheck_all_finds_a_new_offer_after_an_inactive_one(self):
        self.vendor.offer.side_effect = [dict(SCOPE, revision=1, active=False), NEXT]
        self.vendor.cart.side_effect = [dict(CART, total=8500)]
        self.assertEqual(self.check(True)["card"]["revision"], 2)
        self.counts(2, 2, 1)

    def test_both_negative_is_not_a_third_read(self):
        self.vendor.offer.side_effect = [
            dict(OFFER, end_ms=T + device.ledger.DWELL),
            dict(NEXT, stock=False),
        ]
        self.assertEqual(self.check(True), {"status": "unavailable"})
        self.counts(2, 1, 0)

    def test_unrelated_or_lagging_head_never_authorizes_retry(self):
        self.vendor.offer.side_effect = [dict(NEXT, fee=600), dict(NEXT, fee=600)]
        self.vendor.head.side_effect = [dict(NEW, sku="other", revision=5), HEAD]
        self.assertEqual(self.check(True), {"status": "wrong_scope"})
        self.assertEqual(self.check(True), {"status": "behind"})
        self.counts(2, 2, 0)

    def test_stable_cart_mismatch_is_not_a_revision_race(self):
        self.vendor.cart.side_effect = [dict(CART, total=8500)]
        self.vendor.head.side_effect = [HEAD]
        self.assertEqual(self.check(True), {"status": "mismatch"})
        self.counts(1, 1, 1)

    def test_cancellation_during_head_read_prevents_second_offer(self):
        def withdraw():
            self.device("cancel")
            return NEW

        self.vendor.head.side_effect = withdraw
        self.assertEqual(self.check(True), {"status": "cancelled"})
        self.counts(1, 1, 1)

    def test_cart_transport_failure_is_not_retried(self):
        self.vendor.cart.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.check(True)
        self.counts(1, 0, 1)
        self.assertFalse(self.device("status")["pending"])

    def test_older_ticket_retired_before_reading_any_offer(self):
        self.vendor.head.side_effect = [HEAD, NEW]
        old = self.check()["card"]
        self.assertEqual(self.check(True), {"status": "empty", "retire": old["ticket"]})
        self.counts(1, 2, 1)


def expected(rows, scene, mode):
    """Use only observed checkout totals, independent of the offer estimator or SQLite."""
    results = Counter(max_cart=0, wrong=0)
    for quantity in range(1, 5):
        for budget in (95000, 100000, 110000):
            bills = [row["carts"][quantity - 1] for row in rows]
            valid = [
                bill["ok"] and bill["total"] <= quantity * budget for bill in bills
            ]
            for i in range(len(rows) - (2 if scene == "again" else 1)):
                first = valid[i]
                second = scene != "stable" and (
                    mode == "all" or (mode == "positive" and first)
                )
                # The seller advances after each actual offer read in 'again'.
                final = i + int(scene != "stable") + int(scene == "again" and second)
                target = valid[final]
                hit = target and (scene == "stable" or (scene == "change" and second))
                carts = int(first) + int(second and valid[i + 1])
                results.update(
                    trials=1,
                    eligible=int(target),
                    hits=int(hit),
                    miss=int(target and not hit),
                    second=int(second),
                    offer=1 + int(second),
                    cart=carts,
                    head=carts + int(mode == "all" and not first),
                )
                results["max_cart"] = max(results["max_cart"], carts)
    return dict(results)


class Measurements(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(race.FILE.read_bytes())

    def test_independent_counts_for_every_cell_including_retry_dependent_denominators(
        self,
    ):
        rows = race.replay.inputs()
        self.assertEqual(len(rows), 30)
        data = race.verify(self.doc)
        self.assertEqual(set(data), {"stable", "change", "again"})
        for scene, modes in data.items():
            self.assertEqual(set(modes), {"once", "positive", "all"})
            for mode, result in modes.items():
                with self.subTest(scene=scene, mode=mode):
                    self.assertEqual(result, expected(rows, scene, mode))

    def test_reject_changed_sources(self):
        for key in ("code", "retry", "base", "plan"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                race.verify(
                    dict(self.doc, sources=dict(self.doc["sources"], **{key: "stale"}))
                )

    def test_trial_rejects_a_tampered_candidate_before_aggregation(self):
        rows = race.replay.inputs()[:2]
        series = [
            race.replay.public(i + 1, row, T + 50000) for i, row in enumerate(rows)
        ]
        original = race.flow.check
        for change in ({"campaign": "other"}, {"total": 1}, {"revision": 2}):

            def alter_card(*args, update=change, **kwargs):
                action = original(*args, **kwargs)
                if action["status"] == "candidate":
                    action["card"].update(update)
                return action

            with (
                self.subTest(change=change),
                tempfile.TemporaryDirectory() as tmp,
                patch.object(race.flow, "check", alter_card),
                self.assertRaises(ValueError),
            ):
                race.trial(tmp, rows, series, "stable", "once")

    def test_reject_tampered_retries_candidates_counts_and_limits(self):
        for change in (
            {"wrong": 1},
            {"wrong": False},
            {"offer": 697},
            {"trials": 349},
            {"second": 349},
            {"max_cart": 3},
            {"cart": -1},
            {"cart": 697},
            {"hits": 246},
            {"hits": 246, "miss": 1},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                doc = json.loads(race.FILE.read_bytes())
                doc["data"]["change"]["all"].update(change)
                race.verify(doc)

    def test_reject_missing_controls_and_false_hits_under_continuous_change(self):
        self.doc["data"]["again"]["once"].update(hits=1, miss=234)
        with self.assertRaises(ValueError):
            race.verify(self.doc)
        doc = json.loads(race.FILE.read_bytes())
        del doc["data"]["stable"]["once"]
        with self.assertRaises(ValueError):
            race.verify(doc)
