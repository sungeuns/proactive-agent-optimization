"""Post-registration planning with a synthetic Woo response. No store or saved trials."""

import unittest
from copy import deepcopy
from dataclasses import replace
from itertools import permutations, product

from tools import offerwatch_catch_seen_start as study

NOW = 25_000
TERMS = {"sku": "A", "unit": 95_000, "fee": 4_000, "start_ms": 10_000, "end_ms": 35_000}
SHOWN = TERMS | {"shown_ms": 11_000}


def timed(**changes):
    return TERMS | {"status": "timed"} | changes


def row(name="A", identifier=1):
    return {
        "id": identifier,
        "sku": name,
        "type": "simple",
        "is_in_stock": True,
        "is_purchasable": True,
        "is_password_protected": False,
        "on_sale": True,
        "prices": {
            "currency_code": "KRW",
            "currency_minor_unit": 0,
            "price": "95000",
            "regular_price": "125000",
            "sale_price": "95000",
        },
        "extensions": {
            "offerwatch_notice": {"start": 10, "end": 35},
            "offerwatch_fare": {"kr_guest": 4000},
        },
    }


def options(**changes):
    return {
        "registered_ms": {"A": 1000},
        "confirmed": [],
        "cap": 99_000,
        "limit": 1,
        "now_ms": NOW,
        "consent": True,
        "kr_single": True,
    } | changes


def plan(**changes):
    return study.plan(**(options(approved={"A": 1}, products=[row()]) | changes))


class Registration(unittest.TestCase):
    def test_bad_mapping_shapes_are_rejected_before_lookup(self):
        for malformed in (None, 1, [], "A"):
            with self.subTest(value=malformed), self.assertRaises(ValueError):
                study.classify({}, malformed, [], 99_000, 1, NOW)
            with self.subTest(value=malformed), self.assertRaises(ValueError):
                plan(approved=malformed)

    def test_full_scope_and_case_ambiguity(self):
        names = {f"item-{i:03d}": 1 for i in range(100)}
        rows = {s: timed(sku=s) for s in names}
        self.assertEqual(
            study.classify(rows, names, [], 99_000, 100, NOW)["check"], sorted(names)
        )
        for added in ("extra", "ITEM-001"):
            with self.assertRaises(ValueError):
                study.classify(rows, names | {added: 1}, [], 99_000, 100, NOW)
        with self.assertRaises(ValueError):
            study.classify(rows, {"item-000": 1, "ITEM-000": 1}, [], 99_000, 1, NOW)

    def test_before_equal_and_one_millisecond_later(self):
        stamps = {"A": 10_001, "B": 10_000, "C": 9_999}
        items = {k: timed(sku=k) for k in stamps}
        result = study.classify(items, stamps, [], 99_000, 3, NOW)
        self.assertEqual(
            result,
            {
                "preexisting": ["A", "B"],
                "check": ["C"],
                "hold": [],
                "already_shown": [],
                "deferred": [],
            },
        )

    def test_inclusive_start_exclusive_display_headroom(self):
        for start, end in product(
            (NOW - 1, NOW, NOW + 1), (NOW + 3999, NOW + 4000, NOW + 4001)
        ):
            with self.subTest(start=start, end=end):
                result = study.classify(
                    {"A": timed(start_ms=start, end_ms=end)},
                    {"A": 1},
                    [],
                    99_000,
                    1,
                    NOW,
                )
                allowed = start <= NOW and end > NOW + 4000
                self.assertEqual(result["check"], ["A"] if allowed else [])
                self.assertEqual(result["hold"], [] if allowed else ["A"])

    def test_shown_identity_rechecks_each_term_even_at_same_total(self):
        self.assertEqual(plan(confirmed=[SHOWN])["already_shown"], ["A"])
        for old in (
            {"start_ms": 5000, "shown_ms": 5000, "end_ms": 9000},
            {"start_ms": 9000},
            {"end_ms": 36_000},
            {"fee": 0},
            {"unit": 96_000, "fee": 3000},
        ):
            with self.subTest(old=old):
                self.assertEqual(plan(confirmed=[SHOWN | old])["check"], ["A"])
        history = [SHOWN, SHOWN | {"unit": 94_000, "fee": 5000, "shown_ms": 19_000}]
        self.assertEqual(plan(confirmed=history)["already_shown"], ["A"])

    def test_unrelated_product_with_same_terms_still_gets_a_slot(self):
        result = plan(
            approved={"A": 1, "B": 2},
            products=[row("B", 2), row()],
            registered_ms={"B": 1000, "A": 1000},
            confirmed=[SHOWN],
        )
        self.assertEqual(result["already_shown"], ["A"])
        self.assertEqual(result["check"], ["B"])
        self.assertEqual(result["deferred"], [])

    def test_priority_deadline_then_total_then_name_and_zero_budget(self):
        items = {
            "C": timed(sku="C", unit=93_000, fee=5000),
            "B": timed(sku="B", unit=94_000, fee=4000),
            "D": timed(sku="D", unit=92_000, fee=7000),
            "A": timed(end_ms=30_000),
        }
        expected = ["A", "B", "C", "D"]
        for order, cap in product(permutations(items), (0, 1, 3, 100)):
            result = study.classify(
                items, dict.fromkeys(order, 1), [], 99_000, cap, NOW
            )
            self.assertEqual(result["check"], expected[:cap])
            self.assertEqual(result["deferred"], expected[cap:])

    def test_ineligible_cases_cannot_consume_a_checkout(self):
        items = {
            "A": timed(status="no_time"),
            "B": timed(sku="B", fee=None),
            "C": timed(sku="C", fee=4001),
            "D": timed(sku="D", fee=0),
            "E": timed(sku="E", status="no_discount"),
        }
        result = study.classify(items, dict.fromkeys("ABCDEF", 1), [], 99_000, 1, NOW)
        self.assertEqual(result["hold"], list("ABCEF"))
        self.assertEqual(result["check"], ["D"])

    def test_invalid_history_does_not_mark_current_offer_done(self):
        for event in (
            SHOWN | {"sku": "B"},
            SHOWN | {"extra": 1},
            SHOWN | {"start_ms": 1000},
            SHOWN | {"shown_ms": 9999},
            SHOWN | {"shown_ms": NOW + 1},
            SHOWN | {"end_ms": SHOWN["shown_ms"]},
            SHOWN | {"unit": False},
            SHOWN | {"fee": -1},
            TERMS,
        ):
            with self.subTest(event=event), self.assertRaises(ValueError):
                plan(confirmed=[event])

    def test_initial_state_and_history_size_limit(self):
        self.assertEqual(plan()["check"], ["A"])
        history = [SHOWN | {"fee": n} for n in range(200)]
        self.assertEqual(plan(confirmed=history)["check"], ["A"])
        with self.assertRaises(ValueError):
            plan(confirmed=[*history, SHOWN])

    def test_invalid_current_offer_cannot_change_identity(self):
        for bad in (
            timed(sku="X"),
            timed(start_ms=35_000),
            timed(fee=True),
            timed(unit=0),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                study.classify({"A": bad}, {"A": 1}, [], 99_000, 1, NOW)


class PublicSnapshot(unittest.TestCase):
    def test_distinct_plan_buckets_partition_only_the_registered_watch(self):
        approved = {name: i for i, name in enumerate("ABCDEFG", 1)}
        products = [row(name, i) for name, i in approved.items() if name != "B"]
        products[-2]["is_in_stock"] = False
        watch = dict.fromkeys("ABCDEF", 1)
        watch["C"] = 10_000
        result = plan(
            approved=approved, products=products, registered_ms=watch, confirmed=[SHOWN]
        )
        self.assertEqual(
            result,
            {
                "hold": ["B", "F"],
                "preexisting": ["C"],
                "already_shown": ["A"],
                "check": ["D"],
                "deferred": ["E"],
            },
        )

    def test_empty_missing_blocked_or_unavailable_rows_hold(self):
        for products in (
            [],
            [row() | {"is_in_stock": False}],
            [row() | {"is_purchasable": False}],
            [row() | {"is_password_protected": True}],
        ):
            self.assertEqual(plan(products=products)["hold"], ["A"])
        for key in ("offerwatch_notice", "offerwatch_fare"):
            item = row()
            del item["extensions"][key]
            self.assertEqual(plan(products=[item])["hold"], ["A"])
        item = row()
        item["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        self.assertEqual(plan(products=[item], cap=95_000)["check"], ["A"])

    def test_offline_planning_neither_mutates_nor_enlarges_scope(self):
        data = {"approved": {"A": 1, "B": 2}, "products": [row(), row("B", 2)]}
        before = deepcopy(data)
        self.assertEqual(plan(**data)["check"], ["A"])
        self.assertEqual(data, before)
        for bad in (
            {"registered_ms": {"C": 1}},
            {"products": [row("A", 2)]},
            {"products": [row(), row()]},
            {"approved": {"A": 1, "B": 1}},
            {"approved": {"A": 1, "a": 2}},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan(**bad)

    def test_literal_authorizations_and_bounded_inputs(self):
        for bad in (
            {"consent": False},
            {"consent": 1},
            {"kr_single": 1},
            {"kr_single": False},
            {"registered_ms": {}},
            {"registered_ms": {"A": False}},
            {"registered_ms": {"A": NOW + 1}},
            {"registered_ms": {"A": 0}},
            {"cap": True},
            {"limit": -1},
            {"limit": True},
            {"limit": 101},
            {"now_ms": 1.0},
            {"confirmed": {}},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan(**bad)


class PairedRead(unittest.TestCase):
    def setUp(self):
        def fetch(path, headers, _deadline):
            item = row()
            item["extensions"]["offerwatch_echo"] = {
                "check": headers[study.echo.HEADER]
            }
            return study.echo.Response(
                "shop",
                path,
                200,
                "private, no-store",
                None,
                study.w.encode([item]).encode(),
            )

        self.read = study.echo.read(
            store="shop",
            approved={"A": 1},
            fetch=fetch,
            consent=lambda: True,
            until_ms=NOW + 5000,
            clock=lambda: NOW - 1000,
        )
        self.assertIsNotNone(self.read)

    def select(self, page=None, **updates):
        return study.select(
            page if page is not None else self.read,
            **(options(store="shop", origin_current=True) | updates),
        )

    def test_missing_or_invalid_registration_is_rejected(self):
        for value in (None, 42, [], "A"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.select(registered_ms=value)
        opts = options(store="shop", origin_current=True)
        del opts["registered_ms"]
        with self.assertRaises(ValueError):
            study.select(self.read, **opts)

    def test_selection_rejects_malformed_or_out_of_scope_content(self):
        for content in (
            b'[{"sku":"A","sku":"B"}]',
            study.w.encode([row("A", 2)]).encode(),
            study.w.encode([row("other")]).encode(),
        ):
            with self.assertRaises(ValueError):
                self.select(replace(self.read, raw=content))

    def test_one_second_boundary_and_registration_cutoff(self):
        self.assertEqual(self.select()["check"], ["A"])
        self.assertEqual(
            self.select(registered_ms={"A": NOW - 1000})["preexisting"], ["A"]
        )
        for bad in (
            {"registered_ms": {"A": NOW - 999}},
            {"now_ms": NOW + 1},
            {"now_ms": NOW - 1001},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.select(**bad)

    def test_observation_must_follow_request_and_precede_choice(self):
        for stamp in (NOW - 1001, NOW + 1):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                self.select(replace(self.read, observed_ms=stamp))

    def test_recheck_host_and_consent_at_choice_time(self):
        for bad in (
            {"store": "other"},
            {"origin_current": False},
            {"origin_current": 1},
            {"consent": False},
            {"kr_single": False},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.select(**bad)
        with self.assertRaises(ValueError):
            self.select(object())
