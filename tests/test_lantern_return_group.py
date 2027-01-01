"""A shared public read with separate local grants, SQLite files and guest carts."""

import sqlite3
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from examples.lantern.cart import store_cart
from tools.lantern_board_digest import Digest
from tools.lantern_board_watch import enroll
from tools.lantern_return_group import wake_many

OTHER = replace(RULE, item=26, sku="BEAM-18")
EMPTY = replace(SALE, items=SALE.items[:1])
BOTH = replace(SALE, items=(*SALE.items, (OTHER.item, OTHER.sku)))
CODE = SALE.code.lower()


def html(*offers):
    return Digest(offers).render(public=True)


def quote(watch, code, shipping=0):
    cart = store_cart(shipping)
    cart["items"][0].update(id=watch.item, sku=watch.sku)
    cart["coupons"][0]["code"] = code
    return watch.merchant, True, cart


class ReturnGroup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.entries = tuple(self.register(w) for w in (RULE, OTHER))
        self.now = NOW
        self.fetch = Mock(return_value=snapshot(html(BOTH)))
        self.cart = Mock(side_effect=quote)
        self.allowed = Mock(return_value=True)

    def connect(self, file):
        db = sqlite3.connect(file, timeout=0)
        self.addCleanup(db.close)
        return db

    def register(self, watch, initial=EMPTY, memory=False):
        db = self.connect(":memory:" if memory else self.base / watch.sku)
        enroll(
            db,
            watch,
            PAGE,
            marked=True,
            digest=True,
            clock=lambda: NOW,
            permitted=lambda marked, *, digest: marked and digest,
            fetch=lambda _: snapshot(html(initial)),
        )
        return db, watch

    def group(self, entries=None, **kw):
        options = {
            "clock": lambda: self.now,
            "permitted": self.allowed,
            "fetch": self.fetch,
            "read_cart": self.cart,
        }
        return wake_many(
            self.entries if entries is None else entries, PAGE, **(options | kw)
        )

    def states(self, *args, **kw):
        rows = list(self.group(*args, **kw))
        for status, candidate in rows:
            if status != "ready":
                self.assertIsNone(candidate)
        return [s for s, _ in rows]

    def test_one_public_read_two_private_checks_and_reopen(self):
        rows = list(self.group())
        self.assertEqual(
            rows,
            [
                (
                    "ready",
                    {
                        "sku": w.sku,
                        "coupon": SALE.code,
                        "krw": 94200,
                        "until": NOW + 12000,
                    },
                )
                for w in (RULE, OTHER)
            ],
        )
        for db, _ in self.entries:
            self.assertFalse(db.in_transaction)
            db.close()
        reopened = tuple((self.connect(self.base / w.sku), w) for w in (OTHER, RULE))
        self.assertEqual(self.states(reopened), ["spent", "spent"])
        self.fetch.assert_called_once_with(PAGE.path())
        self.assertEqual(
            self.cart.call_args_list, [call(RULE, CODE), call(OTHER, CODE)]
        )

    def test_stop_after_first_yield_and_restore_other_watch(self):
        run = self.group()
        self.fetch.assert_not_called()
        self.assertEqual(next(run)[0], "ready")
        run.close()
        self.cart.assert_called_once_with(RULE, CODE)
        self.assertEqual(self.states(), ["spent", "ready"])
        self.assertEqual(self.fetch.call_count, 2)

    def test_locked_and_closed_database_do_not_block_neighbor(self):
        lock = self.connect(self.base / RULE.sku)
        lock.execute("BEGIN IMMEDIATE")
        self.assertEqual(self.states(), ["retry", "ready"])
        self.cart.assert_called_once_with(OTHER, CODE)
        lock.rollback()
        self.entries[0][0].close()
        self.assertEqual(self.states(), ["retry", "spent"])
        restored = ((lock, RULE), self.entries[1])
        self.assertEqual(self.states(restored), ["ready", "spent"])
        self.assertEqual(self.fetch.call_count, 2)

    def test_pin_mismatch_never_checks_wrong_subject(self):
        a, b = self.entries
        swapped = ((b[0], RULE), (a[0], OTHER))
        self.assertEqual(self.states(swapped), ["retry", "retry"])
        self.allowed.assert_not_called()
        self.fetch.assert_not_called()
        self.cart.assert_not_called()
        self.assertEqual(self.states(), ["ready", "ready"])

    def test_permission_service_outage_is_retryable_denial_is_terminal(self):
        self.assertEqual(
            self.states(permitted=Mock(side_effect=TimeoutError)), ["retry"] * 2
        )
        self.assertEqual(self.states(permitted=lambda _: 1), ["retry"] * 2)
        self.assertEqual(self.states(permitted=lambda _: False), ["revoked"] * 2)
        self.assertEqual(self.states(), ["revoked"] * 2)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_withdraw_between_public_read_and_cart(self):
        def granted(w):
            return w == OTHER or not self.fetch.called

        self.assertEqual(self.states(permitted=granted), ["revoked", "ready"])
        self.assertEqual(self.states(), ["revoked", "spent"])
        self.cart.assert_called_once_with(OTHER, CODE)
        self.fetch.assert_called_once()

    def test_withdraw_during_first_cart(self):
        def granted(w):
            return w == OTHER or not self.cart.called

        self.assertEqual(self.states(permitted=granted), ["revoked", "ready"])
        self.assertEqual(self.states(), ["revoked", "spent"])
        self.assertEqual(self.cart.call_count, 2)

    def test_recheck_next_permission_after_yield(self):
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        self.allowed.return_value = False
        self.assertEqual(list(run), [("revoked", None)])
        self.allowed.return_value = True
        self.assertEqual(self.states(), ["spent", "revoked"])
        self.cart.assert_called_once_with(RULE, CODE)
        self.fetch.assert_called_once()

    def test_existing_and_ambiguous_discount_are_local_to_one_watch(self):
        pair = (self.register(RULE, SALE, memory=True), self.entries[1])
        self.assertEqual(self.states(pair), ["existing", "ready"])
        self.cart.assert_called_once_with(OTHER, CODE)
        self.fetch.return_value = snapshot(html(BOTH, replace(SALE, code="NEXT1000")))
        self.assertEqual(self.states(), ["no_candidate", "spent"])
        self.cart.assert_called_once()

    def test_cart_for_same_coupon_cannot_cross_products(self):
        shared = quote(RULE, CODE)
        self.assertEqual(self.states(read_cart=lambda *_: shared), ["ready", "retry"])
        self.assertEqual(self.states(), ["spent", "ready"])
        self.cart.assert_called_once_with(OTHER, CODE)

    def test_shipping_over_limit_retry_uses_a_new_page(self):
        self.cart.side_effect = lambda w, code: quote(w, code, int(w == OTHER))
        self.assertEqual(self.states(), ["ready", "retry"])
        self.fetch.return_value = snapshot(html(SALE))
        self.assertEqual(self.states(), ["spent", "no_candidate"])
        self.assertEqual(self.fetch.call_count, 2)
        self.assertEqual(self.cart.call_count, 2)

    def test_fetch_failure_or_tamper_retried_once_per_group(self):
        merchant, path, fresh, data = snapshot(html(BOTH))
        for value in (
            TimeoutError(),
            ("other", path, fresh, data),
            (merchant, path + "2", fresh, data),
            (merchant, path, False, data),
            (merchant, path, fresh, dict(data, id=99)),
            snapshot(html(BOTH)[:-1]),
            snapshot(html(replace(BOTH, marked=False))),
        ):
            fetch = Mock(side_effect=[value])
            self.assertEqual(self.states(fetch=fetch), ["retry", "retry"])
            fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_not_called()
        self.assertEqual(self.states(), ["ready", "ready"])

    def test_caller_cannot_inject_a_new_target_between_yields(self):
        record = snapshot(html(SALE))
        run = self.group(fetch=lambda _: record)
        self.assertEqual(next(run)[0], "ready")
        record[3]["content"]["rendered"] = html(BOTH)
        self.assertEqual(list(run), [("no_candidate", None)])
        self.cart.assert_called_once_with(RULE, CODE)
        self.assertEqual(self.states(), ["spent", "ready"])

    def test_pause_over_five_seconds_requires_fresh_cycle(self):
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        self.now += 5001
        self.assertEqual(list(run), [("retry", None)])
        self.cart.assert_called_once_with(RULE, CODE)
        self.assertEqual(self.states(), ["spent", "ready"])
        self.assertEqual(self.fetch.call_count, 2)

    def test_exact_five_second_pause_still_checks_second_cart(self):
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        self.now += 5000
        self.assertEqual(next(run)[0], "ready")
        self.assertEqual(list(run), [])
        self.assertEqual(self.cart.call_count, 2)
        self.fetch.assert_called_once()

    def test_clock_rollback_across_watches(self):
        self.now += 100
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        self.now -= 1
        self.assertEqual(list(run), [("retry", None)])
        self.cart.assert_called_once_with(RULE, CODE)

    def test_sale_and_watch_expiry_apply_separately(self):
        short = replace(RULE, until=NOW + 600)
        entries = (self.register(short, memory=True), self.entries[1])
        self.now += 1
        self.assertEqual(self.states(entries), ["retry", "ready"])
        self.cart.assert_called_once_with(OTHER, CODE)
        self.now = NOW + 11401
        self.assertEqual(self.states(), ["no_candidate", "spent"])
        self.cart.assert_called_once()

    def test_reject_invalid_input_before_callbacks(self):
        a, b = self.entries
        for bad in (
            (),
            [a, b],
            (a, list(b)),
            (a, (b[0],)),
            (a, (b[0], OTHER, None)),
            (a, (b[0], RULE)),
            (a, (a[0], OTHER)),
            (a, (b[0], replace(OTHER, merchant="other"))),
            (a, (b[0], replace(OTHER, item=True))),
            (a, (b[0], None)),
        ):
            with self.assertRaises(ValueError):
                self.states(bad)
        with self.assertRaises(ValueError):
            self.states(clock=lambda: False)
        self.allowed.assert_not_called()
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_maximum_group_reads_once(self):
        entries = tuple(
            self.register(replace(RULE, item=100 + i, sku=f"TEA-{i + 2}"), memory=True)
            for i in range(101)
        )
        with self.assertRaises(ValueError):
            self.states(entries)
        self.fetch.assert_not_called()
        self.assertEqual(self.states(entries[:100]), ["no_candidate"] * 100)
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_not_called()


if __name__ == "__main__":
    unittest.main()
