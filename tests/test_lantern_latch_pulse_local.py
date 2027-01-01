"""Exercise the offline host against real independent seller and device databases."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_local as local

SHOP = "Coast"
A, B = "BOOK", "TEA"
CAPS = {A: 100000, B: 100000}
HIGH = (102000, 102000)
LOW = (99000, 98000)
START = 1800000000000


def stamp(ms):
    return datetime.fromtimestamp(ms // 1000, UTC).isoformat()


def export(
    at,
    totals=HIGH,
    *,
    fees=(4000, 4000),
    ends=(600, 700),
    skus=(A, B),
    codes=("paper", "leaf"),
):
    lines = [
        "id,mpn,price,sale_price,sale_price_effective_date,shipping,availability,observed_at"
    ]
    for sku, mpn, total, fee, end in zip(skus, codes, totals, fees, ends, strict=True):
        period = f"{stamp(START - 1000)}/{stamp(START + end * 1000)}" if end else ""
        lines.append(
            f"{sku},{mpn},120000 KRW,{total - fee} KRW,{period},KR:::{fee} KRW,in_stock,{stamp(at)}"
        )
    return ("\n".join(lines) + "\n").encode()


class Local(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source, self.device = root / "shop.db", root / "agent.db"
        self.now = START
        self.enterContext(patch.object(p.f, "now", side_effect=lambda: self.now))
        self.carts = Mock(side_effect=self.quotes)
        self.emit = Mock(return_value=True)
        self.allowed = Mock(return_value=True)

    def capture(self, sec, totals=HIGH, **kwargs):
        self.now = START + sec * 1000
        return local.capture(self.source, SHOP, export(self.now, totals, **kwargs))

    def begin(self, totals=HIGH):
        self.capture(0, totals)
        initial = local.enroll(self.device, self.source, SHOP, CAPS)
        self.assertEqual(initial["through"], 1)
        self.assertEqual(initial["pending"], {})
        self.assertFalse(initial["may_display"])

    def quotes(self, keys):
        totals = dict(zip((A, B), LOW, strict=True))
        return {
            k: {
                "sku": k,
                "unit": totals[k] - 4000,
                "fee": 4000,
                "total": totals[k],
                "currency": "KRW",
                "stock": True,
                "quantity": 1,
                "at": self.now,
                "end": self.now,
                "until": self.now + 30000,
            }
            for k in keys
        }

    def follow(self, **kwargs):
        return local.follow(self.device, self.source, SHOP, **kwargs)

    def visit(self, **kwargs):
        return local.visit(
            self.device,
            self.source,
            SHOP,
            carts=self.carts,
            emit=self.emit,
            allowed=self.allowed,
            **kwargs,
        )

    def test_invalid_capture_never_publishes_a_new_observation(self):
        future = export(self.now + 1000)
        with self.assertRaises(ValueError):
            local.capture(self.source, SHOP, future)
        self.assertFalse(self.source.exists())
        self.begin()
        self.now += 2000
        for series, raw in (
            ("Other", export(self.now, LOW)),
            (SHOP, export(START, LOW)),
            (SHOP, export(START - 1000, LOW)),
            (SHOP, export(self.now, LOW, skus=(A, "book"))),
            (SHOP, export(self.now, LOW, skus=(A, "JUICE"))),
            (SHOP, export(self.now, LOW, codes=("paper", "new leaf"))),
            (SHOP, export(self.now, LOW).replace(b"in_stock", b"out_of_stock", 1)),
            (SHOP, export(self.now, LOW).replace(b"4000 KRW", b"4000 USD", 1)),
            (SHOP, b"not a catalog"),
        ):
            with (
                self.subTest(series=series, raw=raw[:40]),
                self.assertRaises(ValueError),
            ):
                local.capture(self.source, series, raw)
        self.assertEqual(self.follow()["through"], 1)
        self.assertEqual(
            local.capture(self.source, SHOP, export(self.now, LOW))["through"], 2
        )
        self.assertEqual(set(self.follow()["pending"]), set(CAPS))

    def test_publication_clock_and_same_revision_idempotence(self):
        for sec, totals, status, seq in (
            (0, HIGH, "created", 1),
            (0, HIGH, "duplicate", 1),
            (2, HIGH, "observed", 1),
            (2, HIGH, "duplicate", 1),
            (3, LOW, "changed", 2),
            (4, LOW, "observed", 2),
        ):
            result = self.capture(sec, totals)
            self.assertEqual(
                (result["status"], result["through"], result["observed"]),
                (status, seq, self.now),
            )
        with self.assertRaises(ValueError):
            local.capture(self.source, SHOP, export(START + 3000, LOW))
        with self.assertRaises(ValueError):
            local.capture(self.source, SHOP, export(self.now, HIGH))

    def test_reentry_remains_visible_across_many_identical_polls(self):
        self.begin(LOW)
        self.capture(1, (100001, 98000))
        self.capture(2, LOW)
        for sec in range(3, 100):
            r = self.capture(sec, LOW)
            self.assertEqual(
                (r["through"], r["status"], r["observed"]), (3, "observed", self.now)
            )
        result = self.follow(age_ms=2000)
        self.assertEqual(result["status"], "updated")
        self.assertEqual(
            result["pending"], {A: {"origin": 3, "through": 3, "total": 99000}}
        )
        repeat = self.follow(age_ms=2000)
        self.assertEqual(repeat["status"], "unchanged")
        self.assertEqual(repeat["pending"], result["pending"])
        self.assertEqual(self.visit(age_ms=2000)["cards"], [[A, 99000, 3]])
        self.assertEqual(self.visit(age_ms=2000)["status"], "replayed")
        self.carts.assert_called_once_with((A,))
        self.emit.assert_called_once()
        self.assertEqual(self.follow()["pending"], {})

    def test_price_components_and_sale_deadline_are_independent_of_total(self):
        self.begin()
        self.capture(1, LOW)
        r = self.capture(2, LOW, fees=(3000, 4000))
        self.assertEqual((r["through"], r["status"]), (3, "changed"))
        r = self.capture(3, LOW, fees=(3000, 4000), ends=(15, 700))
        self.assertEqual((r["through"], r["status"]), (4, "changed"))
        work = self.follow()["pending"]
        self.assertEqual(work[A], {"origin": 2, "through": 4, "total": 99000})
        self.now = START + 16000
        self.assertEqual(self.visit()["cards"], [[B, 98000, 2]])
        self.carts.assert_called_once_with((B,))

    def test_full_change_window_is_inclusive_and_overrun_is_atomic(self):
        self.begin()
        peer = self.device.with_name("other.db")
        local.enroll(peer, self.source, SHOP, CAPS)
        for sec in range(1, 33):
            self.capture(sec, LOW if sec % 2 else HIGH)
        latest = self.follow()
        self.assertEqual((latest["through"], latest["pending"]), (33, {}))
        self.capture(33, LOW)
        with self.assertRaises(ValueError):
            local.follow(peer, self.source, SHOP)
        with p.locked(peer, "agent") as state:
            self.assertEqual((state["head"][0], state["pending"]), (1, {}))
        work = self.follow()["pending"]
        self.assertEqual(work[A]["origin"], 34)
        self.assertEqual(work[B]["origin"], 34)

    def test_stale_and_future_source_do_no_work_until_fresh_heartbeat(self):
        self.begin()
        self.capture(1, LOW)
        peer = self.device.with_name("later.db")
        for now in (START, START + 93000):
            self.now = now
            with self.assertRaises(ValueError):
                local.enroll(peer, self.source, SHOP, CAPS)
            self.assertFalse(peer.exists())
            with self.assertRaises(ValueError):
                self.follow()
            with self.assertRaises(ValueError):
                self.visit()
        self.carts.assert_not_called()
        self.emit.assert_not_called()
        with p.locked(self.device, "agent") as state:
            self.assertEqual(state["head"][0], 1)
        self.assertEqual(self.capture(94, LOW)["status"], "observed")
        self.assertEqual(self.visit()["cards"], [[A, 99000, 2], [B, 98000, 2]])
        self.assertEqual(local.enroll(peer, self.source, SHOP, CAPS)["pending"], {})

    def test_other_store_or_wrong_series_never_selects_private_items(self):
        self.begin()
        self.capture(1, LOW)
        # An independently created shop with identical content and label must
        # not inherit the first shop's subscriptions.
        replacement = self.source.with_name("other-source.db")
        local.capture(replacement, SHOP, export(START))
        local.capture(replacement, SHOP, export(self.now, LOW))
        with self.assertRaises(ValueError):
            local.follow(self.device, replacement, SHOP)
        with self.assertRaises(ValueError):
            local.follow(self.device, self.device, SHOP)
        with self.assertRaises((ValueError, FileExistsError)):
            local.enroll(self.source, self.source, SHOP, CAPS)
        with self.assertRaises(ValueError):
            local.enroll(self.device.with_name("other.db"), self.source, "Other", CAPS)
        with self.assertRaises(ValueError):
            local.follow(self.device, self.source, "Other")
        with self.assertRaises(ValueError):
            local.visit(
                self.device,
                self.source,
                "Other",
                allowed=self.allowed,
                carts=self.carts,
                emit=self.emit,
            )
        self.carts.assert_not_called()
        self.emit.assert_not_called()
        self.assertEqual(self.follow()["through"], 2)

    def test_check_age_again_when_the_cart_returns(self):
        self.begin()
        self.capture(1, LOW)
        self.now += 1000
        for age in (True, 0, -1, 1.5, 999, 86400001):
            with self.subTest(age=age), self.assertRaises(ValueError):
                self.visit(age_ms=age)
        self.carts.assert_not_called()

        def late(keys):
            reply = self.quotes(keys)
            self.now += 1
            return reply

        self.carts.side_effect = late
        with self.assertRaises(ValueError):
            self.visit(age_ms=1000)
        self.carts.assert_called_once()
        self.emit.assert_not_called()
        self.assertEqual(set(self.follow()["pending"]), set(CAPS))

    def test_same_terms_heartbeat_during_cart_is_still_the_same_offer(self):
        self.begin()
        self.capture(1, LOW)

        def publish_again(keys):
            reply = self.quotes(keys)
            self.assertEqual(self.capture(2, LOW)["status"], "observed")
            return reply

        self.carts.side_effect = publish_again
        self.assertEqual(self.visit()["status"], "accepted")
        self.assertEqual(self.visit()["status"], "replayed")
        self.carts.assert_called_once()
        self.emit.assert_called_once()

    def test_concurrent_capture_is_idempotent_and_keeps_the_two_roles_private(self):
        barrier = Barrier(6, timeout=5)

        def publish(_):
            barrier.wait()
            return local.capture(self.source, SHOP, export(self.now))["status"]

        with ThreadPoolExecutor(6) as pool:
            responses = list(pool.map(publish, range(6)))
        self.assertCountEqual(responses, ["created"] + ["duplicate"] * 5)
        local.enroll(self.device, self.source, SHOP, {A: 100000})
        self.capture(1, LOW)
        self.assertEqual(self.visit()["cards"], [[A, 99000, 2]])
        self.carts.assert_called_once_with((A,))
        for file in (self.device, self.source):
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_missing_dates_are_held_and_rechecked_on_a_new_revision(self):
        self.begin()
        self.capture(1, LOW, ends=(None, None))
        self.assertEqual(self.visit()["status"], "undated")
        self.carts.assert_not_called()
        self.capture(2, LOW, ends=(600, None))
        self.assertEqual(self.visit()["cards"], [[A, 99000, 2]])
        self.carts.assert_called_once_with((A,))
        self.capture(3, LOW)
        self.assertEqual(self.visit()["cards"], [[B, 98000, 2]])

    def test_shipping_shift_blocks_unchanged_total_only_for_that_item(self):
        self.begin()
        self.capture(1, LOW, fees=(3000, 4000))
        self.assertEqual(self.visit()["cards"], [[B, 98000, 2]])
        self.assertEqual(set(self.follow()["pending"]), {A})
        self.assertEqual(self.visit(page=2)["status"], "held")
        self.emit.assert_called_once()

    def test_denial_and_withdrawal_prevent_both_calls(self):
        self.begin()
        self.capture(1, LOW)
        self.allowed.return_value = False
        self.assertEqual(self.visit()["status"], "denied")
        self.allowed.return_value = True
        p.withdraw(self.device)
        self.assertEqual(self.follow()["status"], "withdrawn")
        self.assertEqual(self.visit()["status"], "withdrawn")
        self.carts.assert_not_called()
        self.emit.assert_not_called()

    def test_advancing_source_during_guest_checkout_blocks_old_prices(self):
        self.begin()
        self.capture(1, LOW)

        def change(keys):
            reply = self.quotes(keys)
            self.capture(2, HIGH)
            return reply

        self.carts.side_effect = change
        result = self.visit()
        self.assertIn(result["status"], ("denied", "superseded"))
        self.emit.assert_not_called()
        self.assertEqual(self.follow()["pending"], {})
        self.assertEqual(self.visit()["status"], "empty")
        self.carts.assert_called_once()

    def test_withdraw_during_guest_checkout_cancels_display(self):
        self.begin()
        self.capture(1, LOW)

        def withdraw(keys):
            p.withdraw(self.device)
            return self.quotes(keys)

        self.carts.side_effect = withdraw
        self.assertEqual(self.visit()["status"], "withdrawn")
        self.emit.assert_not_called()
        self.assertEqual(self.follow()["status"], "withdrawn")

    def test_concurrent_first_visits_charge_only_one_page(self):
        self.begin()
        self.capture(1, LOW)
        barrier = Barrier(6, timeout=5)

        def first(_):
            barrier.wait()
            return self.visit(capacity=1)

        with ThreadPoolExecutor(6) as pool:
            replies = list(pool.map(first, range(6)))
        self.assertEqual(sum(r["status"] == "accepted" for r in replies), 1)
        self.carts.assert_called_once_with((A,))
        self.emit.assert_called_once()
        self.assertEqual(set(self.follow()["pending"]), {B})
        self.assertEqual(self.visit(page=2, capacity=1)["cards"], [[B, 98000, 2]])
        self.assertEqual(self.visit(page=2, capacity=1)["status"], "replayed")
        self.assertEqual(self.carts.call_count, 2)
        self.assertEqual(self.emit.call_count, 2)
