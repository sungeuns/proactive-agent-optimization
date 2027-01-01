"""Local, in-memory API checks for post-registration regular-price evidence."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace

from tools import offerwatch_catch_renew as renew

STORE = "local"
FIRST = 20000
LAST = 20300


def item(sku, identifier, *, regular=False):
    amount = "120000" if regular else "95000"
    extensions = (
        {}
        if regular
        else {
            "offerwatch_notice": {"start": 10, "end": 35},
            "offerwatch_fare": {"kr_guest": 4000},
            renew.EXT: {
                "id": identifier,
                "unit": 120000,
                "from_ms": 14000,
                "to_ms": 14020,
            },
        }
    )
    return {
        "sku": sku,
        "id": identifier,
        "type": "simple",
        "is_in_stock": True,
        "is_purchasable": True,
        "is_password_protected": False,
        "on_sale": not regular,
        "prices": {
            "price": amount,
            "regular_price": "120000",
            "sale_price": "" if regular else amount,
            "currency_code": "KRW",
            "currency_minor_unit": 0,
        },
        "extensions": extensions,
    }


def cart(sku):
    return {
        "bill": {
            "sku": sku,
            "checked_ms": 20100,
            "unit": 95000,
            "fee": 4000,
            "qty": 1,
            "total": 99000,
            "stock": True,
            "on_sale": True,
        },
        "verified": {
            "sku": sku,
            "status": "verified",
            "total": 99000,
            "until_ms": 29000,
            "announced_end_ms": None,
        },
        "guard": {"status": "current", "until_ms": 29000},
    }


class Fixture(unittest.TestCase):
    def setUp(self):
        self.approved = {"A": 11, "B": 12, "C": 13}
        self.products = [item(s, i) for s, i in self.approved.items()]
        self.watches = {
            s: {"registered_ms": 5000, "last_shown_ms": None, "cap": 99000}
            for s in ("A", "B")
        }
        self.opts = {
            "watches": self.watches,
            "consent": True,
            "kr_single": True,
            "limit": 1,
        }
        self.live = {"store": STORE, "origin_current": True}
        self.log = []

    def fetch(
        self,
        at=FIRST,
        products=None,
        *,
        transform=None,
        latency=20,
        consent=lambda: True,
        approved=None,
    ):
        now = at

        def transport(path, headers, deadline):
            nonlocal now
            self.log.append((path, dict(headers), deadline))
            rows = deepcopy(self.products if products is None else products)
            for row in rows:
                row["extensions"]["offerwatch_echo"] = {
                    "check": headers[renew.echo.HEADER]
                }
            now += latency
            response = renew.echo.Response(
                STORE, path, 200, "private, no-store", None, json.dumps(rows).encode()
            )
            return transform(response) if transform else response

        return renew.read(
            store=STORE,
            approved=self.approved if approved is None else approved,
            fetch=transport,
            consent=consent,
            clock=lambda: now,
            until_ms=at + 2000,
        )

    def plan(self, **changes):
        params = self.opts | {
            "approved": self.approved,
            "products": self.products,
            "now_ms": FIRST + 20,
            "requested_ms": FIRST,
        }
        return renew.plan(**(params | changes))

    def observe(self, current, previous=None, **changes):
        options = self.live | {"previous": previous, "now_ms": current.observed_ms}
        return renew.observe(current, **(options | changes))


class Transport(Fixture):
    def test_public_group_echo_and_no_private_fields(self):
        read = self.fetch()
        self.assertEqual((read.requested_ms, read.observed_ms), (FIRST, FIRST + 20))
        self.assertEqual(read.scope, tuple(sorted(self.approved.items())))
        path, headers, deadline = self.log[0]
        self.assertEqual(
            path, renew.echo.path(self.approved) + "%2Cextensions.offerwatch_renew"
        )
        self.assertEqual(headers, renew.echo.headers(headers[renew.echo.HEADER]))
        self.assertEqual(deadline, FIRST + 1001)
        options = self.live | self.opts | {"now_ms": FIRST + 20}
        self.assertEqual(renew.select(read, **options), self.plan())
        self.assertEqual(len(self.log), 1)

    def test_path_store_headers_consent_and_deadline(self):
        for change in (
            {"store": "different"},
            {"path": renew.echo.path(self.approved)},
            {"status": 302},
            {"age": "0"},
            {"cache_control": "public, max-age=1"},
        ):
            with self.subTest(change=change):
                self.assertIsNone(
                    self.fetch(transform=lambda r, d=change: replace(r, **d))
                )
        self.assertIsNone(self.fetch(latency=1001))
        self.assertIsNotNone(self.fetch(latency=1000))
        self.log.clear()
        self.assertIsNone(self.fetch(consent=lambda: False))
        self.assertFalse(self.log)
        consent = iter((True, False))
        self.assertIsNone(self.fetch(consent=lambda: next(consent)))
        self.assertEqual(len(self.log), 1)

    def test_product_missing_outside_interest_or_old_echo(self):
        self.assertIsNone(self.fetch(products=self.products[:2]))
        saved = self.fetch()
        self.assertIsNone(
            self.fetch(at=LAST, transform=lambda r: replace(r, body=saved.raw))
        )
        self.products[2]["id"] = 111
        self.assertIsNone(self.fetch())

    def test_read_must_match_store_scope_and_time_before_processing(self):
        read = self.fetch()
        options = self.live | self.opts | {"now_ms": FIRST + 20}
        for change in (
            {"consent": False},
            {"kr_single": 1},
            {"origin_current": False},
            {"store": "another"},
            {"now_ms": FIRST + 19},
            {"now_ms": FIRST + 1001},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                renew.select(read, **(options | change))
        for bad in (
            replace(read, scope=read.scope[::-1]),
            replace(read, scope=read.scope + (read.scope[-1],)),
            replace(read, observed_ms=FIRST - 1),
        ):
            with self.assertRaises(ValueError):
                self.observe(bad)


class PublicHistory(Fixture):
    def test_regular_price_is_observed_then_preserved_and_replaced(self):
        rows = deepcopy(self.products)
        rows[0] = item("A", 11, regular=True)
        first = self.observe(self.fetch(14000, rows))
        copy = deepcopy(first)
        self.assertEqual(set(first), {"store", "approved", "through_ms", "regular"})
        self.assertEqual(
            first["regular"],
            {"A": {"id": 11, "from_ms": 14000, "to_ms": 14020, "unit": 120000}},
        )
        second = self.observe(self.fetch(15000), first)
        self.assertEqual(second["regular"], first["regular"])
        self.assertEqual(second["through_ms"], 15020)
        rows[0]["prices"].update(price="115000", regular_price="115000")
        rows[1] = item("B", 12, regular=True)
        third = self.observe(self.fetch(16000, rows), second)
        self.assertEqual(third["regular"]["A"]["unit"], 115000)
        self.assertEqual(third["regular"]["A"]["from_ms"], 16000)
        self.assertEqual(set(third["regular"]), {"A", "B"})
        self.assertEqual(first, copy)

    def test_sale_stockout_and_unavailable_items_do_not_create_regular_proof(self):
        self.assertFalse(self.observe(self.fetch())["regular"])
        rows = [item(s, i, regular=True) for s, i in self.approved.items()]
        rows[0]["is_in_stock"] = False
        rows[1]["is_purchasable"] = False
        rows[2]["is_password_protected"] = True
        self.assertFalse(self.observe(self.fetch(products=rows))["regular"])
        # An unpublished or missing item is not evidence of a regular price.
        self.assertEqual(self.plan(products=self.products[1:])["reasons"]["A"], "hold")
        self.assertEqual(
            self.plan(products=rows)["reasons"], {"A": "hold", "B": "hold"}
        )

    def test_sale_start_before_regular_observation_can_still_return_to_discount(self):
        # The advisory signal means "observed regular, now discounted" even when
        # the advertised campaign start predates that regular observation.
        rows = [item(s, i, regular=True) for s, i in self.approved.items()]
        evidence = self.observe(self.fetch(14000, rows))
        for p in self.products:
            p["extensions"][renew.EXT] = evidence["regular"][p["sku"]]
        self.assertEqual(self.plan()["check"], ["A"])
        self.watches["A"]["last_shown_ms"] = 14000
        self.assertEqual(self.plan()["reasons"]["A"], "no_new_evidence")

    def test_previous_history_binding_and_nonoverlap(self):
        rows = [item(s, i, regular=True) for s, i in self.approved.items()]
        previous = self.observe(self.fetch(14980, rows))
        for current in (self.fetch(15000), self.fetch(14990)):
            with self.assertRaises(ValueError):
                self.observe(current, previous)
        fresh = self.fetch(15001)
        self.assertEqual(self.observe(fresh, previous)["through_ms"], 15021)
        for change in (
            {"store": "other"},
            {"approved": self.approved | {"A": 99}},
            {"regular": {"unknown": previous["regular"]["A"]}},
            {"through_ms": 14999},
            {"watches": self.watches},
        ):
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                self.observe(fresh, previous | change)
        previous["regular"]["B"]["id"] = 11
        with self.assertRaises(ValueError):
            self.observe(fresh, previous)


class Selection(Fixture):
    def test_boundaries_on_evidence_and_previous_display(self):
        proof = self.products[0]["extensions"][renew.EXT]
        self.watches["A"]["registered_ms"] = 14000
        self.assertEqual(self.plan()["reasons"]["A"], "no_new_evidence")
        self.watches["A"]["registered_ms"] = 13999
        self.assertEqual(self.plan()["check"], ["A"])
        proof.update(from_ms=19000, to_ms=20000)
        self.assertEqual(self.plan()["reasons"]["A"], "inconsistent")
        proof["to_ms"] = 19999
        self.assertEqual(self.plan()["check"], ["A"])
        proof["unit"] = 95000
        self.assertEqual(self.plan()["reasons"]["A"], "inconsistent")
        for absent in (None, {}, []):
            self.products[0]["extensions"][renew.EXT] = absent
            self.assertEqual(self.plan()["reasons"]["A"], "unconfirmed")

    def test_invalid_proof_sku_and_duration(self):
        ext = self.products[0]["extensions"]
        proof = ext[renew.EXT]
        for invalid in (
            {"id": 12},
            {"id": True},
            {"unit": 0},
            {"to_ms": 13999},
            {"to_ms": 15001},
            {"from_ms": 0},
            {"extra": False},
        ):
            ext[renew.EXT] = proof | invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.plan()
        ext[renew.EXT] = proof | {"to_ms": 15000}
        self.assertEqual(self.plan()["check"], ["A"])

    def test_watch_bounds_budget_and_eligibility(self):
        for change in (
            {"registered_ms": FIRST + 1},
            {"last_shown_ms": 4999},
            {"last_shown_ms": FIRST + 1},
            {"cap": True},
            {"extra": 0},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.plan(watches={"A": self.watches["A"] | change})
        for invalid in (
            {"limit": 101},
            {"limit": -1},
            {"limit": True},
            {"watches": {}},
            {"watches": {"Z": self.watches["A"]}},
            {"now_ms": FIRST + 1001},
        ):
            with self.subTest(keys=list(invalid)), self.assertRaises(ValueError):
                self.plan(**invalid)
        self.assertEqual(self.plan(limit=0)["deferred"], ["A", "B"])
        self.watches["A"]["cap"] = 98999
        self.assertEqual(self.plan()["reasons"]["A"], "hold")
        self.products[1]["extensions"].pop("offerwatch_fare")
        self.assertFalse(self.plan()["check"])

    def test_urgency_then_total_then_name_and_end_exclusive(self):
        self.assertEqual(self.plan()["check"], ["A"])
        self.products[1]["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        self.assertEqual(self.plan()["check"], ["B"])
        self.products[0]["extensions"]["offerwatch_notice"]["end"] = 25
        self.assertEqual(self.plan()["check"], ["A"])
        self.assertEqual(self.plan(now_ms=21000)["reasons"]["A"], "hold")
        self.products[1]["extensions"]["offerwatch_notice"]["start"] = 21
        self.assertEqual(self.plan(now_ms=21000)["reasons"]["B"], "hold")


class Recheck(Fixture):
    def setUp(self):
        super().setUp()
        self.first = self.fetch()
        self.last = self.fetch(LAST)
        self.entry = cart("A")

    def review(self, **changes):
        options = (
            self.live
            | self.opts
            | {
                "first": self.first,
                "last": self.last,
                "now_ms": LAST + 20,
                "entries": {"A": self.entry},
            }
        )
        return renew.review(**(options | changes))

    def test_original_selected_entries_only(self):
        result = self.review()
        self.assertEqual(set(result), {"A"})
        self.assertEqual(result["A"]["status"], "matched")
        self.assertEqual(result["A"]["total"], 99000)
        for bad in ({}, {"B": cart("B")}, {"C": cart("C")}, {"A": cart("B")}):
            with self.subTest(entries=bad), self.assertRaises(ValueError):
                self.review(entries=bad)
        self.assertEqual(len(self.log), 2)

    def test_no_chronology_or_context_shortcuts(self):
        wrong_store = replace(self.last, store="different")
        incomplete = replace(self.last, scope=self.last.scope[:-1])
        for invalid in (
            {"store": "other"},
            {"origin_current": False},
            {"consent": False},
            {"kr_single": False},
            {"last": self.first},
            {"last": wrong_store},
            {"last": incomplete},
            {"now_ms": LAST + 19},
            {"now_ms": LAST + 1001},
            {"last": self.fetch(self.first.observed_ms)},
        ):
            with self.subTest(keys=list(invalid)), self.assertRaises(ValueError):
                self.review(**invalid)

    def test_cart_timestamps_inclusive_only_inside_public_read_gap(self):
        for stamp in (self.first.observed_ms, self.last.requested_ms):
            self.entry["bill"]["checked_ms"] = stamp
            self.assertEqual(self.review()["A"]["status"], "matched")
        for stamp in (self.first.observed_ms - 1, self.last.requested_ms + 1):
            self.entry["bill"]["checked_ms"] = stamp
            self.assertEqual(self.review()["A"], {"status": "hold"})

    def test_missed_consent_or_inconsistent_private_evidence(self):
        self.entry["guard"]["status"] = "cancelled"
        self.assertEqual(self.review()["A"]["status"], "hold")
        self.entry = cart("A")
        self.entry["verified"]["status"] = "expired"
        self.assertEqual(self.review()["A"]["status"], "hold")
        self.entry = cart("A")
        self.entry["bill"].update(total=95000, fee=0)
        self.entry["verified"]["total"] = 95000
        self.assertEqual(self.review()["A"]["status"], "fare_changed")
        self.entry["bill"]["total"] += 1
        with self.assertRaises(ValueError):
            self.review()

    def test_between_read_change_of_regular_proof_invalidates_previous_cart(self):
        for changes in ({"unit": 125000}, {"from_ms": 13999}, {"to_ms": 14021}):
            rows = deepcopy(self.products)
            rows[0]["extensions"][renew.EXT].update(changes)
            with self.subTest(changes=changes):
                last = self.fetch(LAST, rows)
                latest = renew.select(last, **(self.live | self.opts), now_ms=LAST + 20)
                self.assertEqual(latest["check"], ["A"])
                self.assertEqual(self.review(last=last)["A"], {"status": "hold"})

    def test_eligible_on_both_reads_still_requires_identical_terms(self):
        for key, field, value in (
            ("offerwatch_fare", "kr_guest", 0),
            ("offerwatch_notice", "start", 11),
            ("offerwatch_notice", "end", 34),
        ):
            rows = deepcopy(self.products)
            rows[0]["extensions"][key][field] = value
            with self.subTest(field=field):
                self.assertEqual(
                    self.review(last=self.fetch(LAST, rows))["A"], {"status": "hold"}
                )
        rows = deepcopy(self.products)
        rows[0]["prices"].update(price="94000", sale_price="94000")
        self.assertEqual(
            self.review(last=self.fetch(LAST, rows))["A"], {"status": "hold"}
        )

    def test_sale_ended_or_sku_unavailable_after_cart(self):
        a = self.products[0]
        for row in (
            item("A", 11, regular=True),
            a | {"is_in_stock": False},
            a | {"is_purchasable": False},
            a | {"is_password_protected": True},
        ):
            last = self.fetch(LAST, [row, *self.products[1:]])
            self.assertIsNotNone(last)
            self.assertEqual(self.review(last=last)["A"], {"status": "hold"})
        self.products[0]["extensions"].pop(renew.EXT)
        self.assertEqual(self.review(last=self.fetch(LAST))["A"], {"status": "hold"})
        self.assertIsNone(self.fetch(LAST, self.products[1:]))

    def test_competing_price_change_does_not_transfer_the_first_approval(self):
        self.products[1]["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        later = self.fetch(LAST)
        selected = renew.select(later, **(self.live | self.opts), now_ms=LAST + 20)
        self.assertEqual((selected["check"], selected["deferred"]), (["B"], ["A"]))
        self.assertEqual(self.review(last=later)["A"]["status"], "matched")
        with self.assertRaises(ValueError):
            self.review(last=later, entries={"B": cart("B")})
