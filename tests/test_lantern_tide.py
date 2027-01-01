"""Public coupon formats, user ranking, and one private paired-cart decision."""

import json
import sqlite3
import sys
import unittest
from copy import deepcopy
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from tests.test_lantern_tide_pair import cart
from tools import lantern_tide as tide
from tools.lantern_cart import INVALID

FIRST = RULE.item
SECOND, THIRD, FOURTH = FIRST + 1, FIRST + 2, FIRST + 3
PRICES = {10: 104200, FIRST: 104200, SECOND: 110000, THIRD: 109999, FOURTH: 99999}
CODE = SALE.code.lower()


def sku(i):
    return "TEA-1" if i == 10 else f"BEAM-{i - FIRST + 17}"


def audit(*, before=False, members=None, prices=None, fee=15000):
    return {
        "code": SALE.code,
        "end": SALE.end,
        "discount": 10000,
        "members": list(PRICES) if members is None else members,
        "items": [[i, sku(i), p] for i, p in (prices or PRICES).items()],
        "zones": {
            country: {"fee": fee, "minimum": 100000, "before_coupon": basis}
            for country, basis in (("KR", before), ("JP", not before))
        },
    }


def rendered(mode, data):
    return tide.render(tide.terms(data, mode), mode, public=True)


def page(mode, data):
    return snapshot(rendered(mode, data))


def request(
    mode="html", *, intent="save", order=(FIRST, SECOND), ceiling=105000, country="KR"
):
    dest = (
        {}
        if country == "KR"
        else {"country": "JP", "region": "JP13", "postcode": "1000001"}
    )
    watches = tuple(
        replace(RULE, item=i, sku=sku(i), ceiling=ceiling, **dest) for i in order
    )
    return tide.Request(
        tide.ranked.Plan(PAGE, watches, mode == "json", 1), mode, intent
    )


def totals(price, before, fee=15000):
    if price < 100000:
        return price + fee, price - 10000 + fee
    if before or price >= 110000:
        return price, price - 10000
    return price, price - 10000 + fee


def quote(w, code, *, before=False, price=None, discount=10000, fee=15000):
    watch = w.watch(code, SALE.end)
    amount = PRICES[w.item] if price is None else price
    shipping = 0 if amount >= 100000 else fee
    after = shipping if before else (0 if amount - discount >= 100000 else fee)
    return (
        w.merchant,
        True,
        cart(watch, amount, 0, shipping),
        cart(watch, amount, discount, after),
    )


class PublicTerms(unittest.TestCase):
    def test_three_layouts_and_no_private_metadata(self):
        data = audit()
        data.update(private="DO NOT PUBLISH", customer="customer-token", start=NOW)
        original = deepcopy(data)
        for mode in tide.MODES:
            text = rendered(mode, data)
            obj = tide.parse(text, mode)
            self.assertEqual(obj, tide.terms(data, mode))
            self.assertNotIn("customer-token", text)
            self.assertNotIn("DO NOT PUBLISH", text)
            self.assertEqual("<pre>" in text, mode == "json")
            self.assertEqual("쿠폰 적용 후" in text, mode == "html")
            self.assertEqual(len(obj["zones"]["KR"]), 2 if mode == "price" else 3)
            for other in set(tide.MODES) - {mode}:
                with self.assertRaises(INVALID):
                    tide.parse(text, other)
            for forbidden in (False, 1, None):
                with self.assertRaises(INVALID):
                    tide.render(obj, mode, public=forbidden)
        self.assertEqual(data, original)

    def test_invalid_catalog_members_and_shipping(self):
        for mode in tide.MODES:
            for members in ([], [10, 10], [FIRST, 10], [True], [999], (10,)):
                with self.assertRaises(INVALID):
                    tide.terms(audit(members=members), mode)
            for field, value in (
                ("discount", 0),
                ("discount", True),
                ("discount", 100000000),
                ("discount", 100000),
                ("end", True),
                ("end", 0),
                ("code", "bad"),
                ("zones", {}),
                ("items", []),
            ):
                with self.subTest(mode=mode, field=field), self.assertRaises(INVALID):
                    tide.terms(audit() | {field: value}, mode)
            for offset, value in (
                (0, 10),
                (0, True),
                (1, "TEA-1"),
                (1, "bad"),
                (2, 0),
                (2, False),
                (2, 100000000),
            ):
                data = audit(members=[10])
                data["items"][1][offset] = value
                with self.assertRaises(INVALID):
                    tide.terms(data, mode)
            for field, value in (
                ("minimum", 0),
                ("fee", True),
                ("fee", -1),
                ("minimum", 1.0),
            ):
                data = audit()
                data["zones"]["KR"][field] = value
                with self.assertRaises(INVALID):
                    tide.terms(data, mode)
        invalid = audit(before=1)
        for mode in ("html", "json"):
            with self.assertRaises(INVALID):
                tide.terms(invalid, mode)

    def test_exact_catalog_limit_and_untrusted_fields(self):
        for mode in tide.MODES:
            obj = tide.terms(audit(), mode)
            obj["items"] = [[i, f"TEA-{i}", 10000, i == 50] for i in range(1, 101)]
            self.assertEqual(tide.parse(tide.render(obj, mode, public=True), mode), obj)
            obj["items"].append([101, "TEA-101", 10000, False])
            with self.assertRaises(INVALID):
                tide.render(obj, mode, public=True)
            for extra in (
                {"recipient": 1},
                {"profile": "other"},
                {"zones": {"KR": [1, 2]}},
            ):
                with self.assertRaises(INVALID):
                    tide.render(tide.terms(audit(), mode) | extra, mode, public=True)

    def test_malformed_html_missing_or_ambiguous_basis(self):
        raw = rendered("html", audit())
        for text in (
            raw + "\n",
            raw * 2,
            raw.replace("<ul>", "<ol>"),
            raw.replace("대상", "제외"),
            raw.replace("104200원", "0104200원"),
            raw.replace("KR ", "JP "),
            raw.replace(" · 쿠폰 적용 전", ""),
            raw.replace("적용 후", "적용 후/전"),
            raw.replace("TEA-1", "<b>TEA-1</b>"),
            raw.replace("10000원", "10000.0원"),
            tide.HEAD + "x" * 32769,
            None,
            b"html",
        ):
            with self.assertRaises(INVALID):
                tide.parse(text, "html")

    def test_noncanonical_json_and_duplicate_fields(self):
        raw = rendered("json", audit())
        obj = tide.terms(audit(), "json")
        for text in (
            raw.replace("<pre>", ""),
            raw.replace("</pre>", ""),
            raw.replace('{"code":', '{"code":"OTHER","code":'),
            raw.replace('"KR":[', '"KR":null,"KR":['),
            raw.replace("true", "1"),
            raw.replace("104200", "104200.0"),
            raw.replace("104200", "NaN"),
            raw.replace("104200", "null"),
            tide.HEAD + "<pre>" + json.dumps(obj) + "</pre>",
        ):
            with self.assertRaises(INVALID):
                tide.parse(text, "json")

    def test_thresholds_independent_of_intent_or_rank(self):
        for mode, before, country, amount in product(
            tide.MODES,
            (False, True),
            ("KR", "JP"),
            (99999, 100000, 100001, 109999, 110000, 110001),
        ):
            data = audit(before=before, prices={**PRICES, FIRST: amount})
            w = request(mode, country=country).plan.watches[0]
            basis = before if country == "KR" else not before
            expected = {
                totals(amount, flag)
                for flag in ([True, False] if mode == "price" else [basis])
            }
            self.assertEqual(tide.estimates(tide.terms(data, mode), w), expected)


class Wake(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.req = request()
        self.grant = Mock(return_value=True)
        self.fetch = Mock(return_value=page("html", audit()))
        self.cart = Mock(side_effect=quote)

    def connect(self, path=":memory:"):
        db = sqlite3.connect(path, timeout=0)
        self.addCleanup(db.close)
        return db

    def enroll(self, req=None, prior=None, db=None, **overrides):
        req = req or self.req
        db = self.connect() if db is None else db
        options = {
            "clock": lambda: self.now,
            "permitted": self.grant,
            "fetch": lambda _: page(
                req.mode, prior or audit(before=True, members=[10])
            ),
        }
        tide.enroll(db, req, **(options | overrides))
        return db

    def wake(self, db, req=None, **overrides):
        options = {
            "clock": lambda: self.now,
            "permitted": self.grant,
            "fetch": self.fetch,
            "read_cart": self.cart,
        }
        return tide.wake(db, req or self.req, **(options | overrides))

    def test_invalid_request_cannot_fetch(self):
        req = self.req
        for invalid in (
            replace(req, intent="buy"),
            replace(req, mode="json"),
            replace(req, mode="unknown"),
            request(order=(FIRST,)),
            request(order=tuple(PRICES)),
            request(order=(FIRST, FIRST)),
            replace(req, plan=replace(req.plan, carts=2)),
            replace(req, plan=replace(req.plan, marked=True)),
        ):
            with self.assertRaises(ValueError):
                self.enroll(invalid, fetch=self.fetch)
        self.fetch.assert_not_called()
        self.grant.assert_not_called()

    def test_first_return_checks_current_shipping_and_original_ranking(self):
        for mode in tide.MODES:
            req = request(mode)
            db = self.enroll(req)
            fetch = Mock(return_value=page(mode, audit()))
            read = Mock(side_effect=quote)
            result = self.wake(db, req, fetch=fetch, read_cart=read)
            if mode == "price":
                self.assertEqual(result, ("rejected", None))
                read.assert_called_once_with(req.plan.watches[0], CODE)
                self.assertEqual(self.wake(db, req), ("closed", None))
                fetch.assert_called_once_with(PAGE.path())
            else:
                self.assertEqual(
                    result,
                    (
                        "ready",
                        {
                            "sku": sku(SECOND),
                            "krw": 100000,
                            "without": 110000,
                            "coupon": SALE.code,
                            "until": SALE.end * 1000,
                        },
                    ),
                )
                read.assert_called_once_with(req.plan.watches[1], CODE)
                self.assertEqual(self.wake(db, req), ("spent", None))
                self.assertEqual(fetch.call_args_list, [call(PAGE.path())] * 2)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_two_shipping_bases_for_the_eight_planned_rankings(self):
        # Each tuple ends in the expected choices before and after the coupon.
        a, b, c, d = FIRST, SECOND, THIRD, FOURTH
        cases = (
            ("KR", (a, b), 105000, "save", a, b),
            ("JP", (a, b), 120000, "save", a, b),
            ("KR", (c, d, a), 105000, "coupon", c, d),
            ("JP", (a, c, d), 120000, "save", a, d),
            ("KR", (c, a, b, d), 120000, "save", a, b),
            ("JP", (a, c, b, d), 100000, "save", c, b),
            ("KR", (a, b, c, d), 120000, "coupon", a, a),
            ("JP", (d, c, b), 105000, "save", d, d),
        )
        for country, order, cap, intent, early, late in cases:
            baseline = [10, c] if order == (c, a, b, d) else [10]
            prices = {**PRICES, a: 110001} if order == (a, c, b, d) else PRICES
            for basis, mode in product((True, False), tide.MODES):
                with self.subTest(order=order, basis=basis, mode=mode):
                    req = request(
                        mode, intent=intent, order=order, ceiling=cap, country=country
                    )
                    kr_basis = basis if country == "KR" else not basis
                    db = self.enroll(
                        req, prior=audit(before=not kr_basis, members=baseline)
                    )
                    current = page(mode, audit(before=kr_basis, prices=prices))
                    winner = early if basis else late
                    chosen = early if mode == "price" else winner
                    watch = req.plan.watches[order.index(chosen)]
                    read = Mock(
                        return_value=quote(
                            watch, CODE, before=basis, price=prices[chosen]
                        )
                    )
                    result = self.wake(
                        db, req, fetch=Mock(return_value=current), read_cart=read
                    )
                    read.assert_called_once_with(watch, CODE)
                    if chosen != winner:
                        self.assertEqual(result, ("rejected", None))
                    else:
                        original, discounted = totals(prices[winner], basis)
                        self.assertEqual(
                            result,
                            (
                                "ready",
                                {
                                    "sku": sku(winner),
                                    "coupon": SALE.code,
                                    "without": original,
                                    "krw": discounted,
                                    "until": SALE.end * 1000,
                                },
                            ),
                        )
                    db.close()

    def test_ambiguous_basis_hidden_change_is_visible_only_in_complete_layouts(self):
        for mode in tide.MODES:
            req = request(mode)
            db = self.enroll(req)
            fetch = Mock(
                side_effect=[page(mode, audit(before=True)), page(mode, audit())]
            )
            result = self.wake(
                db, req, fetch=fetch, read_cart=lambda w, c: quote(w, c, before=True)
            )
            if mode == "price":
                self.assertEqual(result[0], "ready")
                self.assertEqual(result[1]["krw"], 94200)
                self.assertGreater(
                    totals(104200, False)[1], req.plan.watches[0].ceiling
                )
            else:
                self.assertEqual(result, ("changed", None))
                self.assertEqual(self.wake(db, req), ("closed", None))
            self.assertEqual(fetch.call_count, 2)

    def test_coupon_can_cost_more_than_no_coupon_savings_cannot(self):
        for intent, fee in product(("save", "coupon"), (9999, 10000, 15000)):
            req = request(intent=intent, ceiling=120000)
            db = self.enroll(req)
            fetch = Mock(return_value=page(req.mode, audit(fee=fee)))
            read = Mock(side_effect=lambda w, c, fee=fee: quote(w, c, fee=fee))
            status, payload = self.wake(db, req, fetch=fetch, read_cart=read)
            self.assertEqual(status, "ready")
            expected = FIRST if intent == "coupon" or fee < 10000 else SECOND
            self.assertEqual(payload["sku"], sku(expected))
            self.assertEqual(
                payload["without"] - payload["krw"],
                10000 - fee if expected == FIRST else 10000,
            )
            read.assert_called_once()

    def test_same_budget_one_won_below_and_at_shipping_cutoff(self):
        req = request(order=(THIRD, FOURTH, SECOND), ceiling=105000, intent="coupon")
        result = self.wake(self.enroll(req), req)
        self.assertEqual(result[1]["sku"], sku(FOURTH))
        self.assertEqual((result[1]["without"], result[1]["krw"]), (114999, 104999))
        self.cart.assert_called_once_with(req.plan.watches[1], CODE)

    def test_different_country_and_existing_first_product(self):
        req = request(
            "json", order=(THIRD, FIRST, SECOND, FOURTH), country="JP", ceiling=120000
        )
        db = self.enroll(req, audit(before=True, members=[10, THIRD]))
        fetch = Mock(return_value=page(req.mode, audit()))
        read = Mock(side_effect=lambda w, c: quote(w, c, before=True))
        self.assertEqual(
            self.wake(db, req, fetch=fetch, read_cart=read)[1]["sku"], RULE.sku
        )
        read.assert_called_once_with(req.plan.watches[1], CODE)

    def test_price_rise_since_registration_can_still_save_on_current_price(self):
        req = request(ceiling=100001)
        db = self.enroll(req)
        current = audit(prices={**PRICES, FIRST: 110001})
        result = self.wake(
            db,
            req,
            fetch=lambda _: page(req.mode, current),
            read_cart=lambda w, c: quote(w, c, price=110001),
        )
        self.assertEqual(result[1]["sku"], RULE.sku)
        self.assertEqual((result[1]["without"], result[1]["krw"]), (110001, 100001))

    def test_no_new_member_or_under_budget_option_consumes_one_return(self):
        for prior, current, req in (
            (audit(), audit(), self.req),
            (audit(members=[10]), audit(members=[10]), self.req),
            (audit(members=[10]), audit(), request(ceiling=90000)),
        ):
            db = self.enroll(req, prior)
            fetch = Mock(return_value=page(req.mode, current))
            self.assertEqual(self.wake(db, req, fetch=fetch), ("no_candidate", None))
            self.assertEqual(self.wake(db, req), ("closed", None))
            fetch.assert_called_once()
        self.cart.assert_not_called()

    def test_cart_recheck_catches_any_visible_term_change(self):
        for changed in (
            audit() | {"end": SALE.end + 1},
            audit() | {"code": "OOPS0001"},
            audit() | {"discount": 9900},
            audit(members=[10, FIRST]),
            audit(prices={**PRICES, THIRD: 109998}),
            audit(fee=15001),
        ):
            db = self.enroll()
            fetch = Mock(side_effect=[page("html", audit()), page("html", changed)])
            self.assertEqual(self.wake(db, fetch=fetch), ("changed", None))
            self.assertEqual(self.wake(db), ("closed", None))
            self.assertEqual(fetch.call_count, 2)

    def test_current_amount_and_basis_must_match_both_cart_steps(self):
        req = request(ceiling=120000, intent="coupon")
        first, second = req.plan.watches
        good = quote(first, CODE)
        for bad in (
            quote(first, CODE, before=True),
            quote(first, CODE, price=104201),
            quote(first, CODE, discount=9999),
            quote(first, CODE, fee=14999),
            quote(first, "badcode"),
            quote(second, CODE),
            ("other", *good[1:]),
            (first.merchant, 1, *good[2:]),
            None,
            TimeoutError(),
        ):
            db = self.enroll(req)
            read = Mock(side_effect=[bad])
            self.assertEqual(self.wake(db, req, read_cart=read), ("unverified", None))
            self.assertEqual(self.wake(db, req), ("closed", None))
            read.assert_called_once_with(first, CODE)

    def test_missing_reassigned_or_wrong_merchant_fails_closed(self):
        missing = audit(prices={FIRST: 104200}, members=[FIRST])
        reassigned = audit()
        reassigned["items"][1][1] = "BEAM-77"
        merchant, path, _, data = page("html", audit())
        for response in (
            page("html", missing),
            page("html", reassigned),
            page("json", audit()),
            ("other", path, True, data),
            (merchant, path + "_", True, data),
            (merchant, path, False, data),
            (merchant, path, True, dict(data, id=99)),
            snapshot(""),
        ):
            with self.assertRaises(INVALID):
                self.enroll(fetch=Mock(return_value=response))
            db = self.enroll()
            self.assertEqual(
                self.wake(db, fetch=Mock(return_value=response)), ("unverified", None)
            )
            self.assertEqual(self.wake(db), ("closed", None))
        self.cart.assert_not_called()

    def test_consent_bound_to_full_request_and_rechecked_through_last_fetch(self):
        for stage in ("initial", "page", "cart", "final"):
            db = self.enroll()
            fetch = Mock(return_value=page("html", audit()))
            read = Mock(side_effect=quote)

            def allowed(req, stage=stage, fetch=fetch, read=read):
                self.assertEqual(req, self.req)
                return {
                    "initial": False,
                    "page": not fetch.called,
                    "cart": not read.called,
                    "final": fetch.call_count < 2,
                }[stage]

            self.assertEqual(
                self.wake(db, permitted=allowed, fetch=fetch, read_cart=read),
                ("revoked", None),
            )
            self.assertEqual(self.wake(db), ("revoked", None))
            self.assertEqual(
                fetch.call_count,
                {"initial": 0, "page": 1, "cart": 1, "final": 2}[stage],
            )
            self.assertEqual(read.call_count, int(stage in ("cart", "final")))
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_no_implicit_consent_and_registration_is_atomic(self):
        for grant in (False, 1, None):
            db = self.connect()
            with self.assertRaises(INVALID):
                self.enroll(db=db, permitted=Mock(return_value=grant), fetch=self.fetch)
            self.enroll(db=db)
        self.fetch.assert_not_called()
        db = self.enroll()
        self.assertEqual(self.wake(db, permitted=lambda _: 1), ("unverified", None))
        self.assertEqual(self.wake(db), ("closed", None))
        self.fetch.assert_not_called()

    def test_time_budget_includes_cart_and_verification_page(self):
        for elapsed, status in (
            (5001, "unverified"),
            (5000, "ready"),
            (-1, "unverified"),
        ):
            self.now = NOW
            db = self.enroll()
            calls = []

            def fetch(path, elapsed=elapsed, calls=calls):
                calls.append(path)
                if len(calls) == 2:
                    self.now += elapsed
                return self.fetch(path)

            self.assertEqual(self.wake(db, fetch=fetch)[0], status)
            self.assertEqual(len(calls), 2)
        self.assertEqual(self.cart.call_count, 3)

    def test_coupon_deadline_and_user_window_before_and_after_cart(self):
        for offset, delay, status in (
            (600, 0, "ready"),
            (599, 0, "unverified"),
            (600, 1, "unverified"),
        ):
            self.now = NOW
            db = self.enroll()
            self.now = SALE.end * 1000 - offset

            def read(w, c, delay=delay):
                self.now += delay
                return quote(w, c)

            self.assertEqual(self.wake(db, read_cart=read)[0], status)
        self.now = NOW
        req = self.req
        short = replace(
            req.plan,
            watches=tuple(replace(w, until=NOW + 600) for w in req.plan.watches),
        )
        req = replace(req, plan=short)
        self.assertEqual(self.wake(self.enroll(req), req)[1]["until"], NOW + 600)

    def test_fetch_timeout_on_return_or_verification_is_terminal(self):
        for responses in ([TimeoutError()], [page("html", audit()), TimeoutError()]):
            db = self.enroll()
            read = Mock(side_effect=quote)
            fetch = Mock(side_effect=responses)
            self.assertEqual(
                self.wake(db, fetch=fetch, read_cart=read), ("unverified", None)
            )
            self.assertEqual(self.wake(db), ("closed", None))
            self.assertEqual(read.call_count, len(responses) - 1)

    def test_restart_busy_then_spent_without_repeating_io(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "tide.db"
        self.enroll(db=self.connect(path)).close()
        db = self.connect(path)

        def nested(w, c):
            other = self.connect(path)
            self.assertEqual(
                other.execute("SELECT baseline,used,state FROM ranked").fetchone(),
                (None, 1, "busy"),
            )
            self.assertEqual(self.wake(other), ("busy", None))
            return self.cart(w, c)

        self.assertEqual(self.wake(db, read_cart=nested)[0], "ready")
        db.close()
        reopened = self.connect(path)
        self.assertEqual(self.wake(reopened), ("spent", None))
        with self.assertRaises(sqlite3.Error):
            self.enroll(db=reopened, fetch=self.fetch)
        self.assertEqual(self.fetch.call_count, 2)
        self.cart.assert_called_once()

    def test_unexpected_exception_keeps_consumed_grant_busy(self):
        db = self.enroll()
        with self.assertRaises(RuntimeError):
            self.wake(db, read_cart=Mock(side_effect=RuntimeError))
        self.assertEqual(self.wake(db), ("busy", None))
        self.fetch.assert_called_once()
        self.cart.assert_not_called()

    def test_reordered_changed_request_and_damaged_record_do_not_start_io(self):
        db = self.enroll()
        for changed in (
            request(mode="price"),
            request(mode="json"),
            request(intent="coupon"),
            request(ceiling=105001),
            request(order=(SECOND, FIRST)),
        ):
            with self.assertRaises(ValueError):
                self.wake(db, changed)
        with self.assertRaises(ValueError):
            tide.ranked.wake(
                db,
                self.req.plan,
                clock=lambda: NOW,
                permitted=self.grant,
                fetch=self.fetch,
                read_cart=self.cart,
            )
        with db:
            db.execute("UPDATE ranked SET used=1")
        with self.assertRaises(ValueError):
            self.wake(db)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()


if __name__ == "__main__":
    unittest.main()
