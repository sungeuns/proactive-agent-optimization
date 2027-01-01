"""Private same-device returns against one synthetic public coupon page."""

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
from tools import lantern_board_watch as legacy
from tools import lantern_islands as islands
from tools.lantern_board_digest import Digest
from tools.lantern_islands_many import wake_many

SECOND = replace(RULE, item=26, sku="BEAM-18")
NEITHER = replace(SALE, items=SALE.items[:1])
BOTH = replace(SALE, items=(*SALE.items, (SECOND.item, SECOND.sku)))
CODE = SALE.code.lower()
SCOPE = {"marked": True, "digest": True, "partial": True, "shared": True}


def page(*offers, partial=True):
    prefix = islands.WARNING if partial else ""
    return snapshot(prefix + Digest(offers).render(public=True))


def cart(watch, code, shipping=0):
    data = store_cart(shipping)
    data["items"][0].update(id=watch.item, sku=watch.sku)
    data["coupons"][0]["code"] = code
    return watch.merchant, True, data


class Group(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.now = NOW
        self.fetch = Mock(return_value=page(BOTH))
        self.cart = Mock(side_effect=cart)
        self.grant = Mock(return_value=True)
        self.entries = tuple(self.register(w, disk=True) for w in (RULE, SECOND))

    def connect(self, watch, disk=True):
        db = sqlite3.connect(self.folder / watch.sku if disk else ":memory:", timeout=0)
        self.addCleanup(db.close)
        return db

    def register(
        self, watch, initial=NEITHER, *, disk=False, marked=True, reader=islands
    ):
        db = self.connect(watch, disk)
        reader.enroll(
            db,
            watch,
            PAGE,
            marked=marked,
            digest=True,
            clock=lambda: NOW,
            permitted=lambda _, **kw: (
                kw == {"digest": True, "partial": True}
                if reader is islands
                else kw == {"digest": True}
            ),
            fetch=lambda _: page(replace(initial, marked=marked), partial=False),
        )
        return db, watch

    def group(self, entries=None, **overrides):
        options = {
            "clock": lambda: self.now,
            "permitted": self.grant,
            "fetch": self.fetch,
            "read_cart": self.cart,
        }
        return wake_many(
            self.entries if entries is None else entries, PAGE, **(options | overrides)
        )

    def states(self, entries=None, **options):
        rows = list(self.group(entries, **options))
        for status, payload in rows:
            if status != "ready":
                self.assertIsNone(payload)
        return [s for s, _ in rows]

    def test_explicit_grants_one_partial_fetch_and_separate_carts(self):
        run = self.group()
        self.fetch.assert_not_called()
        for index, (db, watch) in enumerate(self.entries, 1):
            self.assertEqual(
                next(run),
                (
                    "ready",
                    {
                        "sku": watch.sku,
                        "coupon": SALE.code,
                        "krw": 94200,
                        "until": SALE.end * 1000,
                    },
                ),
            )
            self.assertFalse(db.in_transaction)
            self.assertEqual(self.cart.call_count, index)
            self.cart.assert_called_with(watch, CODE)
        self.assertEqual(list(run), [])
        self.fetch.assert_called_once_with(PAGE.path())
        for watch in (RULE, SECOND):
            self.assertIn(call(watch, **SCOPE), self.grant.call_args_list)
        for args, kwargs in self.grant.call_args_list:
            self.assertIn(args, [(RULE,), (SECOND,)])
            self.assertEqual(kwargs, SCOPE)
            self.assertTrue(all(value is True for value in kwargs.values()))

    def test_interrupted_iteration_and_reopen(self):
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        run.close()
        self.cart.assert_called_once_with(RULE, CODE)
        for db, _ in self.entries:
            db.close()
        entries = tuple((self.connect(w), w) for w in (SECOND, RULE))
        self.fetch.return_value = page(BOTH, partial=False)
        self.assertEqual(self.states(entries), ["ready", "spent"])
        self.assertEqual(self.states(entries), ["spent", "spent"])
        self.assertEqual(self.fetch.call_count, 2)
        self.assertEqual(self.cart.call_count, 2)

    def test_withheld_watch_keeps_its_original_baseline(self):
        entries = (self.register(RULE, SALE), self.entries[1])
        only_second = replace(BOTH, items=BOTH.items[-1:])
        self.fetch.return_value = page(only_second)
        self.assertEqual(self.states(entries), ["no_candidate", "ready"])
        self.fetch.return_value = page(BOTH, partial=False)
        self.assertEqual(self.states(entries), ["existing", "spent"])
        self.cart.assert_called_once_with(SECOND, CODE)

    def test_legacy_or_plain_registration_never_authorizes_group(self):
        entries = (
            self.register(RULE, reader=legacy),
            self.register(SECOND, marked=False),
        )
        self.assertEqual(self.states(entries), ["retry", "retry"])
        self.grant.assert_not_called()
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_swapped_or_corrupted_binding_cannot_consume_neighbor(self):
        (a, first), (b, second) = self.entries
        self.assertEqual(self.states(((a, second), (b, first))), ["retry", "retry"])
        self.fetch.assert_not_called()
        with a:
            a.execute("UPDATE board SET baseline=?", (SALE.code,))
        self.assertEqual(self.states(), ["retry", "ready"])
        self.cart.assert_called_once_with(SECOND, CODE)

    def test_database_busy_or_closed_and_recovery(self):
        other = self.connect(RULE)
        other.execute("BEGIN IMMEDIATE")
        self.assertEqual(self.states(), ["retry", "ready"])
        self.entries[0][0].close()
        self.assertEqual(self.states(), ["retry", "spent"])
        other.rollback()
        self.assertEqual(
            self.states(((other, RULE), self.entries[1])), ["ready", "spent"]
        )
        self.assertEqual(self.fetch.call_count, 2)

    def test_missing_shared_authorization_and_denial(self):
        for grant in (
            lambda _: True,
            lambda _, **kw: 1,
            Mock(side_effect=TimeoutError),
        ):
            self.assertEqual(self.states(permitted=grant), ["retry", "retry"])
        self.grant.return_value = False
        self.assertEqual(self.states(), ["revoked", "revoked"])
        self.grant.return_value = True
        self.assertEqual(self.states(), ["revoked", "revoked"])
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_revoke_after_fetch_and_in_another_cart(self):
        def allowed(watch, **kwargs):
            return not (self.fetch.called if watch == RULE else self.cart.called)

        self.assertEqual(self.states(permitted=allowed), ["revoked", "revoked"])
        self.assertEqual(self.states(), ["revoked", "revoked"])
        self.cart.assert_called_once_with(SECOND, CODE)
        self.fetch.assert_called_once()

    def test_second_grant_checked_after_first_yield(self):
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        self.grant.return_value = False
        self.assertEqual(list(run), [("revoked", None)])
        self.cart.assert_called_once_with(RULE, CODE)

    def test_cart_reuse_or_expensive_shipping_requires_fresh_retry(self):
        self.assertEqual(
            self.states(read_cart=Mock(return_value=cart(RULE, CODE))),
            ["ready", "retry"],
        )
        self.assertEqual(
            self.states(read_cart=lambda w, c: cart(w, c, 1)), ["spent", "retry"]
        )
        self.assertEqual(self.states(), ["spent", "ready"])
        self.cart.assert_called_once_with(SECOND, CODE)
        self.assertEqual(self.fetch.call_count, 3)

    def test_invalid_response_does_not_trigger_refetch_or_cart(self):
        merchant, url, fresh, data = page(BOTH)
        for invalid in (
            TimeoutError(),
            ("other", url, fresh, data),
            (merchant, url + "2", fresh, data),
            (merchant, url, False, data),
            (merchant, url, fresh, dict(data, link=PAGE.link + "2")),
            snapshot(""),
            snapshot(islands.WARNING),
            snapshot(islands.WARNING + data["content"]["rendered"]),
            snapshot(data["content"]["rendered"] + "\n"),
            page(replace(BOTH, marked=False)),
        ):
            fetch = Mock(side_effect=[invalid])
            self.assertEqual(self.states(fetch=fetch), ["retry", "retry"])
            fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_not_called()
        self.assertEqual(self.states(), ["ready", "ready"])

    def test_snapshot_immutable_even_if_original_record_is_overwritten(self):
        original = page(SALE)
        run = self.group(fetch=lambda _: original)
        self.assertEqual(next(run)[0], "ready")
        original[3]["content"]["rendered"] = page(BOTH)[3]["content"]["rendered"]
        original[3].clear()
        self.assertEqual(list(run), [("no_candidate", None)])
        self.cart.assert_called_once_with(RULE, CODE)

    def test_timing_is_shared_but_deadlines_are_individual(self):
        early = replace(RULE, until=NOW + 600)
        self.now += 1
        self.assertEqual(
            self.states((self.register(early), self.entries[1])), ["retry", "ready"]
        )
        self.cart.assert_called_once_with(SECOND, CODE)
        self.now = SALE.end * 1000 - 599
        self.assertEqual(self.states(), ["no_candidate", "spent"])
        self.cart.assert_called_once()

    def test_pause_or_bad_clock_requires_retry(self):
        for delta, status in [(-1, "retry"), (5001, "retry"), (5000, "ready")]:
            self.now = NOW + 10
            run = self.group(tuple(self.register(w) for w in (RULE, SECOND)))
            self.assertEqual(next(run)[0], "ready")
            self.now += delta
            self.assertEqual(next(run)[0], status)
            self.assertEqual(list(run), [])
        self.assertEqual(self.cart.call_count, 4)

    def test_public_fetch_spends_entire_budget(self):
        def slow_read(path):
            self.now += 5001
            return self.fetch(path)

        self.assertEqual(self.states(fetch=slow_read), ["retry", "retry"])
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_not_called()
        self.assertEqual(self.states(), ["ready", "ready"])

    def test_first_cart_spends_entire_budget(self):
        def slow_cart(watch, code):
            self.now += 5001
            return self.cart(watch, code)

        self.assertEqual(self.states(read_cart=slow_cart), ["retry", "retry"])
        self.cart.assert_called_once_with(RULE, CODE)
        self.assertEqual(self.states(), ["ready", "ready"])

    def test_no_mutable_or_repeated_entries_or_cross_merchant(self):
        a, b = self.entries
        for bad in (
            (),
            [a, b],
            (a, list(b)),
            (a, (b[0],)),
            (a, (b[0], RULE)),
            (a, (a[0], SECOND)),
            (a, (b[0], replace(SECOND, merchant="other"))),
        ):
            with self.assertRaises(ValueError):
                self.states(bad)
        with self.assertRaises(ValueError):
            self.states(clock=lambda: True)
        self.fetch.assert_not_called()
        self.grant.assert_not_called()
        self.cart.assert_not_called()

    def test_at_most_100_watches(self):
        entries = tuple(
            self.register(replace(RULE, item=100 + i, sku=f"TEA-{i + 2}"))
            for i in range(101)
        )
        with self.assertRaises(ValueError):
            self.states(entries)
        self.assertEqual(self.states(entries[:100]), ["no_candidate"] * 100)
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_not_called()

    def test_one_coupon_for_all_100_still_checks_every_cart(self):
        entries = tuple(
            self.register(replace(RULE, item=100 + i, sku=f"TEA-{i + 2}"))
            for i in range(100)
        )
        targets = tuple((w.item, w.sku) for _, w in entries)
        self.fetch.return_value = page(replace(SALE, items=targets))
        self.assertEqual(self.states(entries), ["ready"] * 100)
        self.assertEqual(self.states(entries), ["spent"] * 100)
        self.fetch.assert_called_once_with(PAGE.path())
        self.assertEqual(self.cart.call_args_list, [call(w, CODE) for _, w in entries])


if __name__ == "__main__":
    unittest.main()
