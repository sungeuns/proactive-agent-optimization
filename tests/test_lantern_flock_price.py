"""Offline checks for opt-in seller guarantees, including a deliberately false promise."""

import sqlite3
import sys
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from examples.lantern.cart import store_cart
from tools import lantern_flock as base
from tools import lantern_flock_price as floor
from tools.lantern_board_digest import Digest
from tools.lantern_islands import WARNING

SECOND = replace(RULE, item=26, sku="BEAM-18")
PLAN = base.Plan(PAGE, (RULE, SECOND), True, 4)
CODE = SALE.code.lower()
BEFORE = replace(SALE, items=SALE.items[:1])
AFTER = replace(SALE, items=(*SALE.items, (SECOND.item, SECOND.sku)))
ROWS = ((10, "TEA-1", 94200), (25, RULE.sku, 94201), (26, SECOND.sku, 94200))


def page(offer, rows=ROWS, *, marked=True):
    notice = Digest((replace(offer, marked=marked),)).render(public=True)
    return snapshot(notice + "\n" + floor.appendix(rows, marked=marked))


def quote(watch, code, shipping=0):
    data = store_cart(shipping)
    data["items"][0].update(id=watch.item, sku=watch.sku)
    data["coupons"][0]["code"] = code
    return watch.merchant, True, data


def prices(first, second):
    return (ROWS[0], (RULE.item, RULE.sku, first), (SECOND.item, SECOND.sku, second))


class Guaranteed(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.fetch = Mock(return_value=page(AFTER))
        self.cart = Mock(side_effect=quote)
        self.grant = Mock(return_value=True)

    def connect(self, file=":memory:"):
        db = sqlite3.connect(file, timeout=0)
        self.addCleanup(db.close)
        return db

    def enroll(self, plan=PLAN, rows=ROWS, *, db=None, **overrides):
        db = self.connect() if db is None else db
        options = {
            "clock": lambda: self.now,
            "permitted": self.grant,
            "fetch": lambda _: page(BEFORE, rows, marked=plan.marked),
        }
        floor.enroll(db, plan, **(options | overrides))
        return db

    def wake(self, db, plan=PLAN, **overrides):
        options = {
            "clock": lambda: self.now,
            "permitted": self.grant,
            "fetch": self.fetch,
            "read_cart": self.cart,
        }
        return floor.wake(db, plan, **(options | overrides))

    def test_both_layouts_one_won_over_is_skipped_equal_is_checked(self):
        for marked in (False, True):
            plan = replace(PLAN, marked=marked, carts=1)
            grant = Mock(return_value=True)
            fetch = Mock(
                side_effect=[page(BEFORE, marked=marked), page(AFTER, marked=marked)]
            )
            db = self.enroll(plan, permitted=grant, fetch=fetch)
            self.assertEqual(
                self.wake(db, plan, permitted=grant, fetch=fetch),
                (
                    "ready",
                    {
                        "sku": SECOND.sku,
                        "coupon": SALE.code,
                        "krw": 94200,
                        "until": SALE.end * 1000,
                    },
                ),
            )
            self.assertEqual(
                fetch.call_args_list, [call(PAGE.path()), call(PAGE.path())]
            )
            self.assertTrue(grant.called)
            self.assertTrue(
                all(c == call(plan, guaranteed=True) for c in grant.call_args_list)
            )
        self.assertEqual(self.cart.call_args_list, [call(SECOND, CODE)] * 2)

    def test_split_is_exact_and_does_not_change_the_snapshot(self):
        for marked in (True, False):
            doc = page(AFTER, marked=marked)
            original = deepcopy(doc)
            body, terms = floor.split(replace(PLAN, marked=marked), doc)
            self.assertEqual(doc, original)
            self.assertEqual(terms, (SALE.code, SALE.end, ROWS))
            self.assertEqual(
                body,
                snapshot(Digest((replace(AFTER, marked=marked),)).render(public=True)),
            )

    def test_all_above_ceiling_rejected_before_registration(self):
        db = self.connect()
        with self.assertRaises(ValueError):
            self.enroll(db=db, rows=prices(94201, 94201))
        self.enroll(db=db)
        self.assertEqual(self.wake(db)[0], "ready")

    def test_equality_does_not_change_rank_or_infer_the_cheapest(self):
        rows = prices(94200, 94100)
        db = self.enroll(rows=rows)
        self.fetch.return_value = page(AFTER, rows)
        self.assertEqual(self.wake(db)[1]["sku"], RULE.sku)
        self.cart.assert_called_once_with(RULE, CODE)

    def test_actual_total_one_won_above_budget_allows_fallback(self):
        rows = prices(94200, 94200)
        db = self.enroll(rows=rows)
        self.fetch.return_value = page(AFTER, rows)
        self.cart.side_effect = lambda w, c: quote(w, c, int(w == RULE))
        self.assertEqual(self.wake(db)[1]["sku"], SECOND.sku)
        self.assertEqual(
            self.cart.call_args_list, [call(RULE, CODE), call(SECOND, CODE)]
        )

    def test_one_won_below_promised_floor_blocks_even_cheaper_valid_cart(self):
        high = replace(RULE, ceiling=94201)
        plan = replace(PLAN, watches=(high, SECOND))
        db = self.enroll(plan)
        self.assertEqual(self.wake(db, plan), ("retry", None))
        self.cart.assert_called_once_with(high, CODE)
        self.cart.side_effect = lambda w, c: quote(w, c, 1)
        self.assertEqual(self.wake(db, plan)[1]["krw"], 94201)
        self.assertEqual(self.cart.call_args_list, [call(high, CODE)] * 2)

    def test_limitation_unobserved_false_minimum_can_hide_first_choice(self):
        # Both real carts would cost 94200. The false 94201 minimum hides the first.
        self.assertEqual(quote(RULE, CODE)[2]["totals"]["total_price"], "94200")
        db = self.enroll()
        self.assertEqual(self.wake(db)[1]["sku"], SECOND.sku)
        self.cart.assert_called_once_with(SECOND, CODE)

    def test_changed_or_missing_terms_block_every_cart_without_spending_budget(self):
        plan = replace(PLAN, carts=1)
        db = self.enroll(plan)
        changes = (
            page(AFTER, prices(94200, 94200)),
            page(AFTER, prices(94202, 94200)),
            page(AFTER, prices(94201, 94199)),
            page(AFTER, ((10, "TEA-1", 94000), *ROWS[1:])),
            page(AFTER, ROWS[1:]),
            page(AFTER, (ROWS[0], ROWS[2])),
            page(AFTER, (*ROWS, (27, "BEAM-19", 94200))),
            page(replace(AFTER, code="BEAM3173")),
            page(replace(AFTER, end=SALE.end + 1)),
            page(AFTER, marked=False),
            snapshot(Digest((AFTER,)).render(public=True)),
        )
        for reply in changes:
            self.fetch.return_value = reply
            self.assertEqual(self.wake(db, plan), ("retry", None))
        self.cart.assert_not_called()
        self.fetch.return_value = page(AFTER)
        self.assertEqual(self.wake(db, plan)[0], "ready")

    def test_reject_missing_watch_or_campaign_product_even_on_enrollment(self):
        for rows in (
            ROWS[1:],
            ROWS[:2],
            (ROWS[0], ROWS[2]),
            (ROWS[0], (25, "BEAM-19", 94201), ROWS[2]),
        ):
            with self.assertRaises(ValueError):
                self.enroll(rows=rows)

    def test_malformed_price_appendix_and_mixed_layouts(self):
        raw = page(AFTER)[3]["content"]["rendered"]
        for text in (
            raw + "\n",
            WARNING + raw,
            raw.replace("94201", "094201"),
            raw.replace("94201", "94201.0"),
            raw.replace("94201", "-1"),
            raw.replace(" data-ow-floor", ""),
            raw.replace(" data-ow-code", ""),
            raw.replace("<ul>\n<li>10 TEA-1 <strong", "<ol>\n<li>10 TEA-1 <strong"),
            raw + "\n" + floor.appendix(ROWS, marked=True),
            Digest((AFTER, replace(AFTER, code="BEAM0002"))).render(public=True)
            + "\n"
            + floor.appendix(ROWS, marked=True),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                floor.split(PLAN, snapshot(text))

    def test_invalid_row_type_cardinality_identity_or_amount(self):
        maximum = tuple((i, f"TEA-{i}", i) for i in range(1, 443))
        self.assertTrue(floor.appendix(maximum, marked=False))
        for rows in (
            (),
            list(ROWS),
            ROWS[::-1],
            (ROWS[0], ROWS[0]),
            (*maximum, (443, "TEA-443", 1)),
            (ROWS[0], (11, "TEA-1", 5)),
            ((True, "TEA-1", 1),),
            *(((1, "TEA-1", value),) for value in (True, 0, -1, 1.5, "94200", 10**18)),
        ):
            with self.assertRaises(ValueError):
                floor.appendix(rows, marked=True)
        with self.assertRaises(ValueError):
            floor.appendix(ROWS, marked=1)

    def test_unapproved_mode_does_not_fetch(self):
        for granted in (False, None, 1):
            with self.assertRaises(ValueError):
                self.enroll(permitted=Mock(return_value=granted), fetch=self.fetch)
        with self.assertRaises(TypeError):
            self.enroll(permitted=lambda plan: True, fetch=self.fetch)
        self.fetch.assert_not_called()
        db = self.enroll()
        self.assertEqual(self.wake(db, permitted=lambda plan: True), ("retry", None))
        self.assertEqual(
            self.wake(db, permitted=Mock(return_value=False)), ("revoked", None)
        )
        self.assertEqual(self.wake(db), ("revoked", None))
        self.fetch.assert_not_called()

    def test_full_plan_grant_before_and_after_each_read(self):
        history = []

        def grant(plan, *, guaranteed):
            self.assertEqual(plan, PLAN)
            self.assertIs(guaranteed, True)
            history.append("grant")
            return "cart" not in history

        def fetch(path):
            history.append("page")
            return page(BEFORE if history.count("page") == 1 else AFTER)

        def cart(w, c):
            history.append("cart")
            return quote(w, c)

        db = self.enroll(fetch=fetch, permitted=grant)
        self.assertEqual(
            self.wake(db, fetch=fetch, permitted=grant, read_cart=cart),
            ("revoked", None),
        )
        self.assertEqual(self.wake(db), ("revoked", None))
        self.assertEqual([s for s in history if s != "grant"], ["page", "page", "cart"])
        for i, s in enumerate(history):
            if s != "grant":
                self.assertEqual((history[i - 1], history[i + 1]), ("grant", "grant"))

    def test_cannot_change_excluded_choice_or_persisted_price_table(self):
        db = self.enroll()
        for plan in (
            replace(PLAN, watches=(SECOND,)),
            replace(PLAN, watches=(SECOND, RULE)),
            replace(PLAN, watches=(replace(RULE, ceiling=94000), SECOND)),
        ):
            with self.assertRaises(ValueError):
                self.wake(db, plan)
        with db:
            db.execute("UPDATE floors SET terms=replace(terms,'94201','94202')")
        with self.assertRaises(ValueError):
            self.wake(db)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_ordinary_reader_cannot_bypass_guarantees_even_with_exact_subset(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        file = Path(temp.name) / "separate.sqlite"
        self.enroll(db=self.connect(file)).close()
        db = self.connect(file)
        self.assertEqual(db.execute("SELECT * FROM ranked").fetchall(), [])
        ordinary = Mock(return_value=snapshot(Digest((AFTER,)).render(public=True)))
        grant = Mock(return_value=True)
        options = {"clock": lambda: NOW, "permitted": grant, "fetch": ordinary}
        for plan in (PLAN, replace(PLAN, watches=(SECOND,))):
            with self.assertRaises((sqlite3.Error, ValueError)):
                base.wake(db, plan, read_cart=self.cart, **options)
            with self.assertRaises((sqlite3.Error, ValueError)):
                base.enroll(db, plan, **options)
            with self.assertRaises(ValueError):
                self.enroll(db=db, plan=plan, fetch=ordinary, permitted=grant)
        ordinary.assert_not_called()
        self.cart.assert_not_called()
        grant.assert_not_called()
        self.assertEqual(self.wake(db)[1]["sku"], SECOND.sku)
        with self.assertRaises(ValueError):
            self.enroll(db=db, fetch=ordinary)
        ordinary.assert_not_called()
        self.assertEqual(self.wake(db), ("spent", None))

    def test_price_reader_cannot_take_over_an_ordinary_registration(self):
        db = self.connect()
        base.enroll(
            db,
            PLAN,
            clock=lambda: NOW,
            permitted=lambda _: True,
            fetch=lambda _: snapshot(Digest((BEFORE,)).render(public=True)),
        )
        with self.assertRaises((sqlite3.Error, ValueError)):
            self.wake(db)
        with self.assertRaises(ValueError):
            self.enroll(db=db, fetch=self.fetch)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_interrupted_enrollment_rolls_back_the_entire_binding(self):
        db = self.connect()

        def denied(plan, *, guaranteed):
            return not db.in_transaction

        with self.assertRaises(ValueError):
            self.enroll(db=db, permitted=denied)
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(), [])
        self.assertEqual(self.wake(self.enroll(db=db))[0], "ready")

    def test_unobserved_price_promise_is_not_replaced_by_an_existing_coupon(self):
        db = self.enroll(fetch=lambda _: page(AFTER))
        self.assertEqual(
            self.wake(db, fetch=lambda _: page(BEFORE)), ("no_candidate", None)
        )
        self.assertEqual(self.wake(db), ("no_candidate", None))
        self.cart.assert_not_called()

    def test_baseline_then_expansion_and_final_reopen(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        file = Path(temp.name) / "prices.sqlite"
        db = self.enroll(db=self.connect(file))
        self.assertEqual(
            self.wake(db, fetch=lambda _: page(BEFORE)), ("no_candidate", None)
        )
        self.assertEqual(self.wake(db)[0], "ready")
        db.close()
        self.assertEqual(self.wake(self.connect(file)), ("spent", None))
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_called_once_with(SECOND, CODE)

    def test_expiry_and_read_timeout_never_start_a_cart(self):
        db = self.enroll()

        def slow_fetch(path):
            self.now += 5001
            return self.fetch(path)

        self.assertEqual(self.wake(db, fetch=slow_fetch), ("retry", None))
        self.now = SALE.end * 1000 - 599
        with self.assertRaises(ValueError):
            self.enroll()
        self.assertEqual(self.wake(db), ("retry", None))
        self.cart.assert_not_called()


if __name__ == "__main__":
    unittest.main()
