"""Exercise one ranked plan through a real SQLite connection and offline Woo fixtures."""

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
from tools import lantern_flock as flock
from tools.lantern_board_digest import Digest
from tools.lantern_islands import WARNING

SECOND = replace(RULE, item=26, sku="BEAM-18")
PLAN = flock.Plan(PAGE, (RULE, SECOND), True, 4)
BASE = replace(SALE, items=SALE.items[:1])
BOTH = replace(SALE, items=(*SALE.items, (SECOND.item, SECOND.sku)))
OTHER = replace(SALE, code="LAMP0002", items=((SECOND.item, SECOND.sku),))
CODE = SALE.code.lower()


def page(*offers, partial=False):
    text = Digest(offers).render(public=True)
    return snapshot(WARNING + text if partial else text)


def quote(watch, code, shipping=0):
    data = store_cart(shipping)
    data["items"][0].update(id=watch.item, sku=watch.sku)
    data["coupons"][0]["code"] = code
    return watch.merchant, True, data


def watches(n):
    return tuple(replace(RULE, item=100 + i, sku=f"TEA-{i + 2}") for i in range(n))


class Ranked(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "plan.sqlite"
        self.now = NOW
        self.fetch = Mock(return_value=page(BOTH))
        self.cart = Mock(side_effect=quote)
        self.grant = Mock(return_value=True)
        self.db = self.connect(self.file)
        self.enroll(self.db)

    def connect(self, path=":memory:"):
        db = sqlite3.connect(path, timeout=0)
        self.addCleanup(db.close)
        return db

    def enroll(self, db, plan=PLAN, initial=None, **changes):
        options = {
            "clock": lambda: self.now,
            "permitted": lambda p: p == plan,
            "fetch": lambda _: page(BASE) if initial is None else initial,
        }
        flock.enroll(db, plan, **(options | changes))
        return db

    def wake(self, db=None, plan=PLAN, **changes):
        options = {
            "clock": lambda: self.now,
            "permitted": self.grant,
            "fetch": self.fetch,
            "read_cart": self.cart,
        }
        return flock.wake(self.db if db is None else db, plan, **(options | changes))

    def status(self, expected, *args, **kwargs):
        self.assertEqual(self.wake(*args, **kwargs), (expected, None))

    def test_requested_order_not_page_order_with_own_ceiling(self):
        high = replace(SECOND, ceiling=94201)
        plan = replace(PLAN, watches=(high, RULE))
        db = self.enroll(self.connect(), plan)
        self.fetch.return_value = page(SALE, OTHER)
        self.cart.side_effect = lambda w, c: quote(w, c, 1 if w == high else 0)
        self.assertEqual(
            self.wake(db, plan),
            (
                "ready",
                {
                    "sku": high.sku,
                    "coupon": OTHER.code,
                    "krw": 94201,
                    "until": OTHER.end * 1000,
                },
            ),
        )
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_called_once_with(high, OTHER.code.lower())
        self.assertTrue(self.grant.called)
        for args, kwargs in self.grant.call_args_list:
            self.assertEqual((args, kwargs), ((plan,), {}))

    def test_shared_code_checks_exact_item_and_persists_spent(self):
        self.cart.side_effect = lambda w, c: quote(w, c, int(w == RULE))
        self.assertEqual(
            self.wake(),
            (
                "ready",
                {
                    "sku": SECOND.sku,
                    "coupon": SALE.code,
                    "krw": RULE.ceiling,
                    "until": SALE.end * 1000,
                },
            ),
        )
        self.assertEqual(
            self.cart.call_args_list, [call(RULE, CODE), call(SECOND, CODE)]
        )
        self.db.close()
        db = self.connect(self.file)
        self.assertEqual(
            db.execute("SELECT baseline,used,state FROM ranked").fetchone(),
            (None, 2, "spent"),
        )
        self.status("spent", db)
        with self.assertRaises(sqlite3.OperationalError):
            self.enroll(db)
        self.status("spent", db)
        self.fetch.assert_called_once()
        self.assertEqual(self.cart.call_count, 2)

    def test_all_sizes_follow_user_rank_on_one_complete_page(self):
        choices = watches(100)
        self.fetch.return_value = page(
            replace(SALE, items=tuple((w.item, w.sku) for w in choices))
        )
        for n in range(1, 101):
            plan = replace(PLAN, watches=choices[:n][::-1], carts=1)
            db = self.enroll(self.connect(), plan)
            self.assertEqual(self.wake(db, plan)[1]["sku"], choices[n - 1].sku)
            self.status("spent", db, plan)
            db.close()
        self.assertEqual(self.fetch.call_count, 100)
        self.assertEqual(self.cart.call_args_list, [call(w, CODE) for w in choices])

    def test_one_hundred_verified_carts_before_last_success(self):
        choices = watches(100)
        plan = replace(PLAN, watches=choices, carts=100)
        db = self.enroll(self.connect(), plan)
        self.fetch.return_value = page(
            replace(SALE, items=tuple((w.item, w.sku) for w in choices))
        )
        self.cart.side_effect = lambda w, c: quote(w, c, int(w != choices[-1]))
        self.assertEqual(self.wake(db, plan)[1]["sku"], choices[-1].sku)
        self.assertEqual(self.cart.call_args_list, [call(w, CODE) for w in choices])
        self.fetch.assert_called_once()

    def test_invalid_plan_rejected_before_any_callbacks(self):
        plans = [
            replace(PLAN, watches=v)
            for v in ((), [RULE], watches(101), (RULE, RULE), (RULE, None))
        ]
        plans += [replace(PLAN, carts=n) for n in (True, 0, -1, 1.5, 101)]
        plans += [replace(PLAN, marked=1), replace(PLAN, page=None)]
        for change in [
            {"item": RULE.item},
            {"sku": RULE.sku},
            {"merchant": "other"},
            {"country": "JP", "region": "JP01", "postcode": "1000001"},
            {"postcode": "12345"},
            {"start": RULE.start + 1},
            {"until": RULE.until + 1},
        ]:
            plans.append(replace(PLAN, watches=(RULE, replace(SECOND, **change))))
        for plan in plans:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.enroll(
                    self.connect(), plan, permitted=self.grant, fetch=self.fetch
                )
        self.grant.assert_not_called()
        self.fetch.assert_not_called()

    def test_cannot_replace_plan_or_tamper_record_even_after_reopening(self):
        for plan in (
            replace(PLAN, watches=PLAN.watches[::-1]),
            replace(PLAN, watches=(RULE, replace(SECOND, ceiling=99999))),
            replace(PLAN, carts=5),
            replace(PLAN, marked=False),
            replace(PLAN, page=replace(PAGE, page=43)),
        ):
            with self.assertRaises(ValueError):
                self.wake(plan=plan)
        for column, value in (
            ("last", NOW - 1),
            ("used", 2),
            ("state", "spent"),
            ("baseline", "[]"),
        ):
            db = self.enroll(self.connect())
            with db:
                db.execute(f"UPDATE ranked SET {column}=?", (value,))
            with self.assertRaises(ValueError):
                self.wake(db)
        self.fetch.assert_not_called()
        self.grant.assert_not_called()
        self.cart.assert_not_called()

    def test_baseline_stays_fixed_when_original_code_disappears(self):
        db = self.enroll(self.connect(), initial=page(SALE))
        self.fetch.return_value = page(BASE)
        self.status("no_candidate", db)
        self.fetch.return_value = page(SALE)
        self.status("no_candidate", db)
        self.fetch.return_value = page(BOTH)
        self.assertEqual(self.wake(db)[1]["sku"], SECOND.sku)
        self.cart.assert_called_once_with(SECOND, CODE)

    def test_different_code_for_same_item(self):
        db = self.enroll(self.connect(), initial=page(SALE))
        self.fetch.return_value = page(replace(SALE, code=OTHER.code))
        self.assertEqual(self.wake(db)[1]["coupon"], OTHER.code)
        self.cart.assert_called_once_with(RULE, OTHER.code.lower())

    def test_incomplete_ambiguous_mismatched_or_wrong_format(self):
        merchant, path, fresh, data = page(BOTH)
        for invalid in (
            page(BOTH, partial=True),
            page(BOTH, replace(SALE, code=OTHER.code)),
            page(replace(BOTH, marked=False)),
            page(replace(SALE, items=((RULE.item, "TEA-2"),))),
            page(replace(SALE, items=((99, RULE.sku),))),
            snapshot(""),
            snapshot(BOTH.render(public=True)),
            snapshot(data["content"]["rendered"] + "\n"),
            ("other", path, fresh, data),
            (merchant, path + "2", fresh, data),
            (merchant, path, False, data),
            (merchant, path, fresh, dict(data, id=41)),
        ):
            db = self.connect()
            with self.assertRaises(ValueError):
                self.enroll(db, initial=invalid)
            self.assertFalse(db.in_transaction)
            self.enroll(db)
            fetch = Mock(return_value=invalid)
            self.status("retry", fetch=fetch)
            fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_not_called()
        self.assertEqual(self.wake()[0], "ready")

    def test_unmarked_requires_its_own_authorized_plan(self):
        plan = replace(PLAN, marked=False)
        db = self.enroll(self.connect(), plan, page(replace(BASE, marked=False)))
        self.status("retry", db, plan)
        self.fetch.return_value = page(replace(BOTH, marked=False))
        self.assertEqual(self.wake(db, plan)[1]["sku"], RULE.sku)
        self.cart.assert_called_once_with(RULE, CODE)

    def test_unknown_first_cart_blocks_fallback_even_if_lower_is_valid(self):
        merchant, _, good = quote(RULE, CODE)
        variation = quote(RULE, CODE)
        variation[2]["items"][0]["type"] = "variation"
        for invalid in (
            TimeoutError(),
            None,
            (merchant, False, good),
            ("other", True, good),
            (merchant, True, {}),
            quote(SECOND, CODE),
            quote(RULE, "wrong"),
            variation,
            (merchant, True, dict(good, errors=["error"])),
        ):
            db = self.enroll(self.connect())
            read = Mock(side_effect=[invalid, quote(SECOND, CODE)])
            self.status("retry", db, read_cart=read)
            read.assert_called_once_with(RULE, CODE)
            self.assertEqual(self.wake(db)[1]["sku"], RULE.sku)

    def test_higher_ambiguous_or_expiring_blocks_lower(self):
        self.fetch.return_value = page(OTHER, SALE, replace(SALE, code="TEAS0003"))
        self.status("retry")
        self.fetch.return_value = page(OTHER, replace(SALE, end=NOW // 1000))
        self.status("retry")
        self.cart.assert_not_called()
        self.fetch.return_value = page(OTHER)
        self.assertEqual(self.wake()[1]["sku"], SECOND.sku)

    def test_budget_spans_timeouts_and_reopen(self):
        self.status("retry", fetch=Mock(side_effect=TimeoutError))
        self.cart.side_effect = TimeoutError
        self.status("retry")
        self.db.close()
        db = self.connect(self.file)
        self.cart.side_effect = lambda w, c: quote(w, c, 1)
        self.status("over_budget", db)
        self.status("exhausted", db)
        self.status("exhausted", db)
        self.assertEqual(
            self.cart.call_args_list,
            [call(RULE, CODE), call(RULE, CODE), call(SECOND, CODE), call(RULE, CODE)],
        )
        self.assertEqual(
            db.execute("SELECT used,baseline FROM ranked").fetchone(), (4, None)
        )

    def test_last_failed_attempt_is_terminal(self):
        plan = replace(PLAN, carts=1)
        for error in (TimeoutError(), quote(RULE, CODE, 1)):
            db = self.enroll(self.connect(), plan)
            read = Mock(side_effect=[error])
            self.status("exhausted", db, plan, read_cart=read)
            self.status("exhausted", db, plan)
            read.assert_called_once_with(RULE, CODE)
        self.cart.assert_not_called()

    def test_enrollment_requires_boolean_permission_and_nonretrograde_time(self):
        for grant, clock in (
            (False, NOW),
            (1, NOW),
            (True, RULE.start - 1),
            (True, True),
        ):
            db = self.connect()
            with self.assertRaises(ValueError):
                self.enroll(
                    db,
                    permitted=Mock(return_value=grant),
                    clock=Mock(return_value=clock),
                    fetch=self.fetch,
                )
            self.enroll(db)
        self.fetch.assert_not_called()
        self.status("retry", permitted=lambda _: 1)
        self.fetch.assert_not_called()

    def test_revocation_during_fetch_or_cart_clears_baseline_and_blocks_reenrollment(
        self,
    ):
        for stage in ("before", "fetch", "cart"):
            db = self.enroll(self.connect())
            fetch = Mock(return_value=page(BOTH))
            cart = Mock(side_effect=quote)

            def permitted(plan, stage=stage, fetch=fetch, cart=cart):
                self.assertEqual(plan, PLAN)
                return stage != "before" and not (
                    fetch.called if stage == "fetch" else cart.called
                )

            self.status("revoked", db, permitted=permitted, fetch=fetch, read_cart=cart)
            self.assertEqual(fetch.call_count, int(stage != "before"))
            self.assertEqual(cart.call_count, int(stage == "cart"))
            self.assertEqual(
                db.execute("SELECT baseline FROM ranked").fetchone(), (None,)
            )
            with self.assertRaises(sqlite3.OperationalError):
                self.enroll(db)
            self.status("revoked", db)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_withdrawal_on_second_option_remains_revoked_after_restart(self):
        def permitted(plan):
            return self.cart.call_count < 2

        self.cart.side_effect = lambda w, c: quote(w, c, int(w == RULE))
        self.status("revoked", permitted=permitted)
        self.assertEqual(self.cart.call_count, 2)
        self.db.close()
        self.status("revoked", self.connect(self.file))
        self.fetch.assert_called_once()
        self.assertEqual(self.cart.call_count, 2)

    def test_permission_timeout_after_quote_never_displays_or_falls_back(self):
        def permitted(plan):
            if self.cart.called:
                raise TimeoutError
            return True

        self.status("retry", permitted=permitted)
        self.cart.assert_called_once_with(RULE, CODE)
        self.assertEqual(self.db.execute("SELECT used FROM ranked").fetchone(), (1,))
        self.assertEqual(self.wake()[1]["sku"], RULE.sku)

    def test_enrollment_grant_expires_while_fetching(self):
        db = self.connect()
        with self.assertRaises(ValueError):
            self.enroll(db, permitted=lambda _: not self.fetch.called, fetch=self.fetch)
        self.fetch.assert_called_once_with(PAGE.path())
        self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(), [])
        self.enroll(db)

    def test_wall_clock_rollback_even_after_a_failed_wake(self):
        self.now = NOW + 100
        self.status("retry", fetch=Mock(side_effect=TimeoutError))
        self.now -= 1
        self.status("retry")
        self.status("retry", clock=lambda: True)
        self.fetch.assert_not_called()
        self.now += 1

        def backward(w, c):
            self.now -= 1
            return self.cart(w, c)

        self.status("retry", read_cart=backward)
        self.status("retry")
        self.cart.assert_called_once_with(RULE, CODE)

    def test_timeout_budget_shared_across_reads_and_carts(self):
        for elapsed in (5001, 5000):
            self.now = NOW
            db = self.enroll(self.connect())

            def slow_read(path):
                self.now += 2000
                return self.fetch(path)

            def slow_cart(w, c, elapsed=elapsed):
                self.now += elapsed - 2000 if w == RULE else 0
                return self.cart(w, c)

            result = self.wake(db, fetch=slow_read, read_cart=slow_cart)
            if elapsed == 5001:
                self.assertEqual(result, ("retry", None))
            else:
                self.assertEqual(result[0], "ready")
        self.assertEqual(self.cart.call_count, 2)

    def test_exact_deadline_and_shorter_user_window(self):
        plan = replace(PLAN, watches=(replace(RULE, until=NOW + 1000),))
        db = self.enroll(self.connect(), plan)
        self.now += 400
        self.assertEqual(self.wake(db, plan)[1]["until"], NOW + 1000)
        self.now = SALE.end * 1000 - 599
        self.status("retry")
        self.cart.assert_called_once_with(plan.watches[0], CODE)

    def test_ordered_fallback_checks_the_second_coupon_deadline_separately(self):
        later = replace(OTHER, end=OTHER.end + 10)
        self.fetch.return_value = page(later, SALE)
        self.now = SALE.end * 1000 - 600
        self.cart.side_effect = lambda w, c: quote(w, c, int(w == RULE))
        result, payload = self.wake()
        self.assertEqual(result, "ready")
        self.assertEqual(payload["until"], later.end * 1000)
        self.assertEqual(payload["sku"], SECOND.sku)
        self.assertEqual(
            self.cart.call_args_list,
            [call(RULE, CODE), call(SECOND, later.code.lower())],
        )

    def test_coupon_expires_during_top_choice_quote(self):
        self.now = SALE.end * 1000 - 600

        def late_quote(watch, code):
            self.now += 1
            return self.cart(watch, code)

        self.status("retry", read_cart=late_quote)
        self.cart.assert_called_once_with(RULE, CODE)

    def test_recursive_wake_is_busy_and_attempt_already_charged(self):
        other = self.connect(self.file)

        def nested(w, c):
            self.assertEqual(
                other.execute("SELECT state,used FROM ranked").fetchone(), ("busy", 1)
            )
            self.status("busy", other)
            return quote(w, c)

        self.assertEqual(self.wake(read_cart=nested)[0], "ready")
        self.status("spent", other)
        self.fetch.assert_called_once()
        self.cart.assert_not_called()

    def test_unhandled_callback_crash_preserves_busy_on_reopen(self):
        with self.assertRaises(RuntimeError):
            self.wake(read_cart=Mock(side_effect=RuntimeError))
        self.db.close()
        self.status("busy", self.connect(self.file))
        self.fetch.assert_called_once()
        self.cart.assert_not_called()

    def test_transaction_and_locked_database_do_not_start_io(self):
        other = self.connect(self.file)
        other.execute("BEGIN IMMEDIATE")
        with self.assertRaises(ValueError):
            self.wake(other)
        with self.assertRaises(sqlite3.OperationalError):
            self.wake()
        self.fetch.assert_not_called()
        self.cart.assert_not_called()
        other.rollback()
        self.assertEqual(self.wake()[0], "ready")


if __name__ == "__main__":
    unittest.main()
