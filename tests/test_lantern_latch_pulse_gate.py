"""Check the final cart decision and durable claims on real local agent databases."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from tools import lantern_latch_pulse_gate as gate
from tools import lantern_latch_pulse_hybrid as hybrid

A, B = "SKU0000", "SKU0001"
SHOP = "Shop-KR"
NOW = 11000


def quote(sku, total):
    return {
        "sku": sku,
        "at": 10500,
        "end": 10800,
        "until": 13000,
        "stock": True,
        "quantity": 1,
        "currency": "KRW",
        "unit": 95000,
        "fee": total - 95000,
        "total": total,
    }


class PulseGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.device = Path(tmp.name) / "agent.db"
        hybrid.read(
            self.device, SHOP, {A: 100000, B: 100000}, 1, 9000, {A: 101000, B: 102000}
        )
        result = hybrid.advance(self.device, SHOP, 2, 10000, {A: 97000, B: 99000})
        self.assertEqual(set(result["pending"]), {A, B})
        self.carts = {A: quote(A, 97000), B: quote(B, 99000)}
        self.request = {
            "series": SHOP,
            "through": 2,
            "deadline": 13000,
            "carts": self.carts,
        }
        self.emit = Mock(return_value=True)
        self.allowed = Mock(return_value=True)
        clock = patch.object(gate.f, "now", return_value=NOW)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def deliver(self, **changes):
        return gate.deliver(
            self.device, self.request | changes, self.emit, allowed=self.allowed
        )

    def state(self):
        with gate.p.locked(self.device, "agent") as state:
            return state

    def page(self, page=1, capacity=1):
        from tools.lantern_latch_pulse_page import deliver_page

        return deliver_page(
            self.device,
            self.request,
            self.emit,
            allowed=self.allowed,
            page=page,
            capacity=capacity,
        )

    def test_on_demand_pages_do_not_drop_overflow_or_auto_advance(self):
        self.carts[B]["until"] = 12000
        for index, capacity in (
            (0, 1),
            (True, 2),
            (2, 1),
            (1, False),
            (1, 0),
            (1, 2001),
        ):
            with self.assertRaises(ValueError):
                self.page(index, capacity)
        self.assertEqual(self.page()["cards"], [[B, 99000, 2]])
        self.assertEqual(self.page()["status"], "replayed")
        self.assertEqual(set(self.state()["pending"]), {A})
        self.carts[A] = quote(A, 98000)
        self.assertEqual(self.page(2)["status"], "held")
        self.emit.assert_called_once()
        self.carts[A] = quote(A, 97000)
        self.assertEqual(self.page(2)["cards"], [[A, 97000, 2]])
        self.assertEqual(self.page(2)["status"], "empty")
        self.assertEqual(self.emit.call_count, 2)
        gate.p.withdraw(self.device)
        self.assertEqual(self.page(2)["status"], "withdrawn")
        self.assertNotIn("page", self.state())

    def test_parallel_retry_of_one_view_never_releases_next_page(self):
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(self.page, [1] * 6))
        self.assertEqual(sum(r["status"] == "accepted" for r in results), 1)
        self.emit.assert_called_once()
        self.assertEqual(set(self.state()["pending"]), {B})
        self.allowed.return_value = False
        self.assertEqual(self.page(2)["status"], "denied")
        self.allowed.return_value = True
        self.clock.return_value = 12250
        self.assertEqual(self.page(2)["status"], "stale")
        self.assertEqual(set(self.state()["pending"]), {B})

    def test_new_revision_requires_new_page_and_fresh_evidence(self):
        self.page()
        hybrid.advance(self.device, SHOP, 3, 11000, {A: 101000, B: 99000})
        with self.assertRaises(ValueError):
            self.page(2)
        self.request["through"] = 3
        with self.assertRaises(ValueError):
            self.page()
        self.carts[B].update(at=11000, end=11000)
        self.assertEqual(self.page()["cards"], [[B, 99000, 2]])

    def test_one_view_across_large_candidate_lists(self):
        from tools.lantern_latch_pulse_page import deliver_page

        for n, limit in ((3, 2), (18, 2), (25, 2), (37, 3), (2000, 2)):
            device = self.device.with_name(f"list-{n}.db")
            skus = [f"K{i:04}" for i in range(n)]
            hybrid.read(
                device,
                SHOP,
                dict.fromkeys(skus, 100000),
                1,
                9000,
                dict.fromkeys(skus, 101000),
            )
            hybrid.advance(device, SHOP, 2, 10000, dict.fromkeys(skus, 99000))
            req = self.request | {"carts": {k: quote(k, 99000) for k in skus}}
            seen = []
            for page in range(1, 2 if n > 100 else (n + limit - 1) // limit + 1):
                result = deliver_page(
                    device,
                    req,
                    self.emit,
                    allowed=self.allowed,
                    page=page,
                    capacity=limit,
                )
                self.assertEqual(result["status"], "accepted")
                self.assertLessEqual(len(result["cards"]), limit)
                seen.extend(card[0] for card in result["cards"])
            with gate.p.locked(device, "agent") as s:
                self.assertEqual(seen + sorted(s["pending"]), skus)

    def test_malformed_second_quote_rolls_back_the_entire_selection(self):
        for changes in (
            {"sku": A},
            {"currency": "USD"},
            {"quantity": True},
            {"stock": 1},
            {"fee": -1},
            {"fee": 0},
            {"total": None},
            {"unit": 0},
            {"quantity": 2},
            {"at": 9999},
            {"end": 10499},
            {"end": NOW + 1},
            {"at": NOW + 1, "end": NOW + 1},
            {"until": False},
            {"stock": False},
            {"note": "extra"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.deliver(carts={A: self.carts[A], B: self.carts[B] | changes})
        for key in self.carts[B]:
            incomplete = self.carts[B].copy()
            del incomplete[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                self.deliver(carts={A: self.carts[A], B: incomplete})
        for change in (
            {"series": "Other"},
            {"through": 1},
            {"carts": {"unknown": self.carts[A]}},
            {"deadline": 10000},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.deliver(**change)
        self.emit.assert_not_called()
        self.assertEqual(set(self.state()["pending"]), {A, B})
        self.assertEqual(self.deliver()["status"], "accepted")

    def test_deadline_and_quote_windows_are_exclusive_and_retryable(self):
        self.assertEqual(self.deliver(deadline=NOW + gate.MARGIN)["status"], "expired")
        short = self.carts[A] | {"until": NOW + gate.MARGIN}
        self.assertEqual(self.deliver(carts={A: short})["status"], "stale")
        self.clock.return_value = self.carts[A]["at"] + gate.WINDOW
        self.assertEqual(self.deliver()["status"], "stale")
        self.emit.assert_not_called()
        self.clock.return_value -= 1
        self.assertEqual(self.deliver()["status"], "accepted")
        self.emit.assert_called_once_with(
            ((A, 97000), (B, 99000)), self.clock.return_value + 1
        )

    def test_partial_retries_hold_missing_stock_and_changed_price(self):
        missing = self.carts[A] | {
            "stock": False,
            "quantity": 0,
            "fee": None,
            "total": None,
        }
        changed = quote(B, 98000)
        self.assertEqual(self.deliver(carts={})["status"], "held")
        self.assertEqual(self.deliver(carts={A: missing, B: changed})["status"], "held")
        self.emit.assert_not_called()
        self.assertEqual(
            self.deliver(carts={A: missing, B: self.carts[B]})["cards"], [[B, 99000, 2]]
        )
        self.assertEqual(set(self.state()["pending"]), {A})
        self.assertEqual(
            self.deliver(deadline=NOW + gate.MARGIN + 1)["cards"], [[A, 97000, 2]]
        )
        self.emit.assert_called_with(((A, 97000),), NOW + 1)
        self.assertEqual(self.deliver()["status"], "empty")
        self.assertEqual(self.emit.call_count, 2)

    def test_stale_cart_does_not_shorten_the_other_cards_window(self):
        result = self.deliver(
            carts={
                A: self.carts[A] | {"until": NOW},
                B: self.carts[B] | {"until": 12000},
            }
        )
        self.assertEqual(result["cards"], [[B, 99000, 2]])
        self.emit.assert_called_once_with(((B, 99000),), 12000 - gate.MARGIN)
        self.assertEqual(self.deliver()["cards"], [[A, 97000, 2]])

    def test_consent_must_be_true_at_both_checks(self):
        self.allowed.side_effect = [False, 1, True, False]
        for _ in range(2):
            self.assertEqual(self.deliver()["status"], "denied")
        self.assertEqual(self.deliver()["status"], "uncertain")
        self.assertEqual(self.deliver()["status"], "empty")
        self.emit.assert_not_called()

    def test_clock_rollback_or_expiry_after_claim_prevents_emission(self):
        for sku, stamp in ((A, NOW - 1), (B, 10500 + gate.WINDOW)):
            self.clock.side_effect = [NOW, stamp]
            result = self.deliver(carts={sku: self.carts[sku]})
            self.assertEqual(result["status"], "uncertain")
        self.assertEqual(self.deliver()["status"], "empty")
        self.emit.assert_not_called()

    def between_locks(self, action):
        original = gate.p.locked
        fired = False

        @contextmanager
        def interleaved(path, role):
            nonlocal fired
            with original(path, role) as state:
                yield state
            if not fired:
                fired = True
                action()

        with patch.object(gate.p, "locked", interleaved):
            return self.deliver()

    def test_withdrawal_after_claim_wipes_the_claim_before_emission(self):
        result = self.between_locks(lambda: gate.p.withdraw(self.device))
        self.assertEqual(result, {"status": "withdrawn", "through": 2, "cards": []})
        self.assertEqual(self.state(), {"closed": True, "head": [2]})
        self.emit.assert_not_called()

    def test_new_revision_after_claim_supersedes_it_and_allows_reentry(self):
        result = self.between_locks(
            lambda: hybrid.advance(self.device, SHOP, 3, 10100, {A: 101000, B: 102000})
        )
        self.assertEqual(result["status"], "superseded")
        self.emit.assert_not_called()
        hybrid.advance(self.device, SHOP, 4, 10200, {A: 97000, B: 102000})
        self.assertEqual(self.deliver(through=4)["cards"], [[A, 97000, 4]])
        self.assertEqual(self.state()["handoffs"][A], [4, 97000, 4, "accepted"])

    def test_ambiguous_delivery_does_not_retry_either_claim(self):
        self.emit.side_effect = [TimeoutError("ack lost"), False]
        with self.assertRaises(TimeoutError):
            self.deliver(carts={A: self.carts[A]})
        self.assertEqual(self.state()["handoffs"][A], [2, 97000, 2, "uncertain"])
        result = self.deliver()
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(result["cards"], [[B, 99000, 2]])
        self.assertEqual(self.deliver()["status"], "empty")
        self.assertEqual(self.emit.call_count, 2)

    def parallel(self, batches):
        start = Barrier(len(batches), timeout=3)

        def consume(batch):
            start.wait()
            return self.deliver(carts={sku: self.carts[sku] for sku in batch})

        with ThreadPoolExecutor(len(batches)) as workers:
            return list(workers.map(consume, batches))

    def test_simultaneous_consumers_send_a_shared_batch_once(self):
        results = self.parallel([(A, B)] * 4)
        self.assertCountEqual(
            [r["status"] for r in results], ["accepted", "empty", "empty", "empty"]
        )
        self.emit.assert_called_once()
        self.assertEqual(self.state()["pending"], {})

    def test_simultaneous_disjoint_carts_each_get_one_claim(self):
        results = self.parallel([(A,), (B,)])
        self.assertEqual([r["status"] for r in results], ["accepted", "accepted"])
        self.assertCountEqual(
            [call.args[0] for call in self.emit.call_args_list],
            [((A, 97000),), ((B, 99000),)],
        )
        self.assertEqual(
            self.state()["handoffs"],
            {A: [2, 97000, 2, "accepted"], B: [2, 99000, 2, "accepted"]},
        )
