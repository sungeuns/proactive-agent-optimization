"""Run the original group contract on the indexed reader and compare both implementations."""

import sys
import unittest
from dataclasses import replace
from itertools import product
from pathlib import Path
from unittest.mock import Mock, call, patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __package__:
    from . import test_lantern_islands_many as original
else:
    import test_lantern_islands_many as original

from examples.lantern.board import NOW, PAGE, RULE, SALE, digest_snapshots, snapshot
from tools import lantern_board_digest as digest
from tools import lantern_islands as islands
from tools import lantern_islands_index as index
from tools import lantern_islands_many as repeated


class Indexed(original.Group):
    """All inherited cases use the indexed implementation, including SQLite reopen."""

    def group(self, entries=None, **overrides):
        options = {
            "clock": lambda: self.now,
            "permitted": self.grant,
            "fetch": self.fetch,
            "read_cart": self.cart,
        }
        return index.wake_many(
            self.entries if entries is None else entries, PAGE, **(options | overrides)
        )

    def test_one_canonical_parse_for_100_watches_at_151_offers(self):
        _, current = digest_snapshots()
        self.assertEqual((len(current.offers), current.validate()), (151, 450))
        # Select distinct catalog neighbors and include the watched item last.
        neighbors = sorted(
            {pair for o in current.offers[:-1] for pair in o.items if pair[0] >= 100}
        )
        entries = tuple(
            self.register(replace(RULE, item=pid, sku=sku))
            for pid, sku in neighbors[:99]
        ) + (self.entries[0],)
        raw = islands.WARNING + current.render(public=True)
        self.fetch.return_value = snapshot(raw)
        with (
            patch.object(islands, "_canonical", wraps=islands._canonical) as canonical,
            patch.object(digest, "parse", wraps=digest.parse) as parse,
        ):
            rows = list(self.group(entries))
            canonical.assert_called_once_with(raw, returning=True)
            parse.assert_called_once_with(current.render(public=True))
        self.fetch.assert_called_once_with(PAGE.path())
        self.assertEqual(len(rows), 100)
        self.assertEqual(rows[-1][0], "ready")
        self.assertEqual(rows[-1][1]["sku"], RULE.sku)
        self.assertEqual(
            self.cart.call_count, sum(status == "ready" for status, _ in rows)
        )

    def test_one_attempt_on_malformed_partial_and_fresh_parse_on_retry(self):
        self.fetch.return_value = snapshot(islands.WARNING + "invalid")
        with patch.object(islands, "_canonical", wraps=islands._canonical) as canonical:
            self.assertEqual(self.states(), ["retry", "retry"])
            self.assertEqual(canonical.call_count, 1)
            self.fetch.return_value = original.page(original.BOTH)
            self.assertEqual(self.states(), ["ready", "ready"])
            self.assertEqual(canonical.call_count, 2)
            self.assertEqual(self.states(), ["spent", "spent"])
            self.assertEqual(canonical.call_count, 2)
        self.assertEqual(self.fetch.call_count, 2)

    def test_no_parsing_without_explicit_consent(self):
        with patch.object(islands, "_canonical", wraps=islands._canonical) as canonical:
            self.assertEqual(self.states(permitted=lambda *_a, **_kw: 1), ["retry"] * 2)
            self.assertEqual(
                self.states(permitted=lambda *_a, **_kw: False), ["revoked"] * 2
            )
            canonical.assert_not_called()
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_later_registration_rechecked_after_first_handoff(self):
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        db = self.entries[1][0]
        self.assertFalse(db.in_transaction)
        with db:
            db.execute("UPDATE board SET baseline=?", (SALE.code,))
        self.assertEqual(list(run), [("retry", None)])
        self.cart.assert_called_once_with(RULE, original.CODE)

    def test_revocation_during_fetch_precedes_malformed_digest_or_sku(self):
        wrong = replace(SALE, items=((RULE.item, "WRONG-1"),))
        for bad in (snapshot("broken"), original.page(wrong)):
            for impl in (repeated, index):
                entries = tuple(self.register(w) for w in (RULE, original.SECOND))
                fetch = Mock(return_value=bad)

                def permitted(subject, *, seen=fetch, **scope):
                    return subject != RULE or not seen.called

                rows = list(
                    impl.wake_many(
                        entries,
                        PAGE,
                        clock=lambda: NOW,
                        permitted=permitted,
                        fetch=fetch,
                        read_cart=self.cart,
                    )
                )
                self.assertEqual(rows[0], ("revoked", None))
                fetch.assert_called_once_with(PAGE.path())
                self.cart.assert_not_called()
                self.assertEqual(
                    self.states(
                        entries,
                        fetch=Mock(return_value=original.page(original.NEITHER)),
                    ),
                    ["revoked", "no_candidate"],
                )

    def test_no_parse_when_every_permission_is_withdrawn_during_fetch(self):
        def permitted(_watch, **_scope):
            return not self.fetch.called

        with patch.object(islands, "_canonical", wraps=islands._canonical) as parse:
            self.assertEqual(self.states(permitted=permitted), ["revoked"] * 2)
            parse.assert_not_called()
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_not_called()

    def test_each_position_observes_its_own_expiry_after_yield(self):
        just_open = replace(SALE, end=NOW // 1000 + 1, items=original.BOTH.items)
        self.fetch.return_value = original.page(just_open)
        run = self.group()
        self.assertEqual(next(run)[0], "ready")
        self.now += 401
        self.assertEqual(list(run), [("no_candidate", None)])
        self.cart.assert_called_once_with(RULE, original.CODE)

    def test_differential_identity_overlap_and_price(self):
        other = original.SECOND
        scenarios = (
            (original.page(original.BOTH), ["ready", "ready"]),
            (
                original.page(original.BOTH, replace(SALE, code="TEAS1111")),
                ["no_candidate", "ready"],
            ),
            (
                original.page(
                    replace(
                        original.BOTH,
                        items=((RULE.item, "WRONG-1"), (other.item, other.sku)),
                    )
                ),
                ["retry", "ready"],
            ),
            (
                original.page(
                    replace(
                        original.BOTH, items=((other.item, other.sku), (71, RULE.sku))
                    )
                ),
                ["retry", "ready"],
            ),
            (original.page(original.NEITHER), ["no_candidate", "no_candidate"]),
            (original.page(original.BOTH, partial=False), ["ready", "ready"]),
        )
        for response, expected in scenarios:
            for shipping in (0, 1):
                outcomes = []
                for impl in (repeated, index):
                    entries = tuple(self.register(w) for w in (RULE, other))
                    cart = Mock(
                        side_effect=lambda w, code, fee=shipping: original.cart(
                            w, code, fee if w == other else 0
                        )
                    )
                    fetch = Mock(return_value=response)
                    values = list(
                        impl.wake_many(
                            entries,
                            PAGE,
                            clock=lambda: NOW,
                            permitted=self.grant,
                            fetch=fetch,
                            read_cart=cart,
                        )
                    )
                    fetch.assert_called_once_with(PAGE.path())
                    persisted = [
                        db.execute("SELECT * FROM board").fetchone()
                        for db, _ in entries
                    ]
                    outcomes.append((values, persisted, cart.call_args_list))
                self.assertEqual(outcomes[0], outcomes[1])
                wanted = expected.copy()
                if shipping and wanted[1] == "ready":
                    wanted[1] = "retry"
                self.assertEqual([s for s, _ in outcomes[1][0]], wanted)

    def test_100_prices_are_verified_in_separate_carts(self):
        entries = tuple(
            self.register(replace(RULE, item=100 + i, sku=f"TEA-{i + 2}"))
            for i in range(100)
        )
        products = tuple((w.item, w.sku) for _, w in entries)
        self.fetch.return_value = original.page(replace(SALE, items=products))
        self.cart.side_effect = lambda w, code: original.cart(w, code, w.item % 2)
        with patch.object(digest, "parse", wraps=digest.parse) as parse:
            self.assertEqual(self.states(entries), ["ready", "retry"] * 50)
            parse.assert_called_once()
        self.assertEqual(
            self.cart.call_args_list, [call(w, original.CODE) for _, w in entries]
        )
        self.cart.side_effect = original.cart
        self.assertEqual(self.states(entries), ["spent", "ready"] * 50)
        self.assertEqual(self.cart.call_count, 150)
        self.assertEqual(self.fetch.call_count, 2)

    def test_all_64_two_item_enrollment_and_current_memberships(self):
        # Each mask assigns two possible watched products to a coupon. Keep a
        # third unmonitored item so the coupon always has a legitimate scope.
        watches = (RULE, original.SECOND)

        def offer(mask, code):
            items = original.NEITHER.items + tuple(
                (w.item, w.sku) for i, w in enumerate(watches) if mask & (1 << i)
            )
            return replace(SALE, items=items, code=code)

        for initial, known, new in product(range(4), repeat=3):
            with self.subTest(initial=initial, known=known, new=new):
                baseline = offer(initial, SALE.code)
                entries = tuple(self.register(w, baseline) for w in watches)
                self.fetch.return_value = original.page(
                    offer(known, SALE.code), offer(new, "NEXT1111")
                )
                rows = list(self.group(entries))
                for bit, (state, candidate) in enumerate(rows):
                    mask = 1 << bit
                    if not ((known ^ new) & mask):
                        self.assertEqual((state, candidate), ("no_candidate", None))
                    elif initial & known & mask:
                        self.assertEqual((state, candidate), ("existing", None))
                    else:
                        self.assertEqual(state, "ready")
                        self.assertEqual(candidate["sku"], watches[bit].sku)
                        self.assertEqual(
                            candidate["coupon"],
                            SALE.code if known & mask else "NEXT1111",
                        )
                for db, _ in entries:
                    db.close()


if __name__ == "__main__":
    unittest.main()
