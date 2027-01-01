"""Offline Store API and guest panel boundaries. No HTTP, clocks or state."""

import unittest

from tests import test_bouquet_parse as fixture
from tools import packing as p

A, B = fixture.WATCH
P = fixture.POLICY
START, END = fixture.BEGAN, fixture.DONE
SEC, MS = fixture.BASE, fixture.T
REJECT = (ValueError, KeyError, TypeError, AttributeError)
BAD_FEES = (-1, True, False, None, 0.0, "0", [], {}, 10**12)


def label(s):
    return f'<small class="ow-pack">비회원 1개 포장비 {s}원</small>'


def product(item=A, fee=0, **proof):
    x = fixture.entry(item, **proof)
    x["extensions"][p.FIELD] = {"packing": fee}
    x["price_html"] += label(f"{fee:,}")
    return x


def ordinary(item=A):
    x = fixture.entry(item)
    x.update(
        on_sale=False,
        extensions={p.b.FIELD: [], p.FIELD: []},
        price_html=fixture.amount("111,000"),
    )
    x["prices"].update(price="111000", sale_price="")
    return x


def read(x, mode="list", item=A):
    return p.price(x, item, mode, START, END)


def line(item=A, fee=0, **changes):
    return fixture.evidence(item) | {"packing": fee} | changes


def packet(*offers):
    return p.c.compact({"extensions": {p.FIELD: {"offers": list(offers)}}})


def rows():
    return [read(product(i), "cart", i) for i in (A, B)]


class PackingPrice(unittest.TestCase):
    def test_fee_source_and_sale_marker_vary_only_by_control(self):
        for fee in (0, 1, 1000, 10**12 - 1):
            for mode in p.MODES:
                with self.subTest(fee=fee, mode=mode):
                    result = read(product(fee=fee), mode)
                    self.assertEqual(result["item"], 11)
                    self.assertEqual(result["unit"], 97500)
                    self.assertEqual(
                        result["fee"],
                        fee if mode in ("list", "guard", "refresh", "label") else None,
                    )
                    self.assertEqual(
                        result["offer"], None if mode == "html" else fixture.evidence()
                    )
                    self.assertEqual(
                        read(ordinary(), mode),
                        {
                            "item": 11,
                            "sale": False,
                            "unit": 111000,
                            "offer": None,
                            "fee": None,
                        },
                    )

    def test_label_must_be_unique_canonical_trailing_krw(self):
        body = fixture.entry()["price_html"]
        good = label("1,000")
        for bad in (
            "",
            "00",
            "01",
            "1,00",
            "1,,000",
            "1000",
            "1,000.00",
            "１,０００",
            "−1",
            "+1",
            " 1",
            "1,000,000,000,000",
        ):
            with self.subTest(bad=bad), self.assertRaises(REJECT):
                read({"price_html": body + label(bad)}, "label")
        for text in (
            body,
            good + body,
            body + good * 2,
            body + good + "\n",
            fixture.sale() + good,
            body + good.replace("원", "$"),
            body + good.replace("1개", "2개"),
            body + good.replace("비회원", "회원"),
            body + good.replace("<small", "<small hidden"),
            body + "<!--" + good + "-->",
            body + good + "<script>1</script>",
            body.replace("&#8361;", "$") + good,
            body.replace("97,500", "97,501") + good,
        ):
            with self.subTest(end=text[-80:]), self.assertRaises(REJECT):
                read({"price_html": text}, "label")

    def test_label_limit_counts_full_utf8_bytes_including_fee(self):
        body = product()["price_html"]
        exact = body.replace("Original", " " * (8192 - len(body.encode())) + "Original")
        self.assertEqual(len(exact.encode()), 8192)
        self.assertEqual(read({"price_html": exact}, "label")["fee"], 0)
        with self.assertRaises(REJECT):
            read({"price_html": exact.replace("Original", " Original")}, "label")

    def test_api_fee_is_a_single_nonnegative_integer(self):
        for record in (
            None,
            [],
            {},
            1,
            {"packing": 0, "other": 1},
            *({"packing": x} for x in BAD_FEES),
        ):
            bad = product()
            bad["extensions"][p.FIELD] = record
            for mode in ("list", "guard", "refresh"):
                with self.subTest(mode=mode, record=record), self.assertRaises(REJECT):
                    read(bad, mode)
        bad = product()
        del bad["extensions"][p.FIELD]
        with self.assertRaises(REJECT):
            read(bad)
        self.assertIsNone(read(bad, "cart")["fee"])

    def test_inconsistent_sale_status_cannot_silently_remove_a_candidate(self):
        for mode in ("list", "cart"):
            with self.subTest(mode=mode), self.assertRaises(REJECT):
                read(product() | {"on_sale": False}, mode)
            for key in (p.FIELD, p.b.FIELD):
                x = ordinary()
                x["extensions"][key] = product()["extensions"][key]
                with self.subTest(mode=mode, key=key), self.assertRaises(REJECT):
                    read(x, mode)
        x = ordinary()
        x["price_html"] += label("0")
        with self.assertRaises(REJECT):
            read(x, "label")

    def test_currency_and_next_proof_must_bind_to_actual_sale(self):
        for patch in (
            {"currency_minor_unit": False},
            {"currency_minor_unit": 2},
            {"currency_code": "USD"},
            {"price": "097500"},
            {"sale_price": "97000"},
            {"regular_price": "97500"},
        ):
            x = product()
            x["prices"].update(patch)
            for mode in ("cart", "list"):
                with self.subTest(patch=patch, mode=mode), self.assertRaises(REJECT):
                    read(x, mode)
        for bad in (
            {},
            [],
            None,
            fixture.evidence(sku="WRONG"),
            fixture.evidence(unit=97501),
            fixture.evidence(read=SEC + 6),
        ):
            x = product()
            x["extensions"][p.b.FIELD] = bad
            with self.subTest(proof=bad), self.assertRaises(REJECT):
                read(x, "cart")


class PackingPanel(unittest.TestCase):
    def test_panel_reranks_in_private_order_without_mutating_original(self):
        before = rows()
        # Merchant panels may serve other watchers and need not be ordered.
        revised = p.panel(
            packet(line(B, 1000), line([19, "OTHER", 1]), line(A, 1)),
            before,
            P,
            START,
            END,
        )
        self.assertEqual([x["fee"] for x in revised], [1, 1000])
        self.assertEqual(before, rows())
        self.assertEqual(p.candidates(before, P, MS, END), [11, 2])
        self.assertEqual(p.candidates(revised, P, MS, END), [2])
        waived = p.panel(packet(line(B, 1001), line(A, 0)), revised, P, START, END)
        self.assertEqual(p.candidates(waived, P, MS, END), [11])

    def test_panel_requires_all_and_only_watched_sales_within_merchant_group(self):
        before = rows()
        before[0] = read(ordinary(), "cart")
        self.assertEqual(p.panel(packet(line(B)), before, P, START, END)[0], before[0])
        with self.assertRaises(REJECT):
            p.panel(packet(line(A), line(B)), before, P, START, END)
        extra = [line([i, f"ITEM-{i}", 1]) for i in range(20, 29)]
        p.panel(packet(line(A), line(B), *extra[:8]), rows(), P, START, END)
        for offers in (
            (),
            (line(B),),
            (line(A),),
            (line(A), line(A), line(B)),
            (line(A), line(B), *extra),
            (line(A), line(B), extra[0], extra[0]),
        ):
            with self.subTest(length=len(offers)), self.assertRaises(REJECT):
                p.panel(packet(*offers), rows(), P, START, END)
        with self.assertRaises(ValueError):
            p.panel(packet(line(A), line(B)), rows()[:1], P, START, END)

    def test_panel_detects_missing_extra_or_duplicate_keys(self):
        raw = packet(line(A), line(B))
        for bad in (
            b"{}",
            b"[]",
            raw[:-1],
            raw + b"\xff",
            raw.replace(b'"offers":', b'"offers":[],"offers":'),
            raw.replace(b'"packing":', b'"packing":100,"packing":', 1),
            raw.replace(b'"offers":', b'"new":1,"offers":'),
            packet({k: v for k, v in line().items() if k != "packing"}, line(B)),
            packet(line(added=1), line(B)),
        ):
            with self.subTest(length=len(bad)), self.assertRaises(REJECT):
                p.panel(bad, rows(), P, START, END)

    def test_panel_binds_identity_instance_amount_dates_and_fee_type(self):
        for edit in (
            {"product": True},
            {"product": 3},
            {"sku": "lead-b"},
            {"unit": 97501},
            {"regular_at": SEC + 3},
            {"end": SEC + 91},
            {"read": SEC + 6},
            {"read": SEC + 8},
            {"read": float(SEC + 7)},
            {"instance": "abcdef00-0000-4000-8000-abcdefabcdef"},
            *({"packing": x} for x in BAD_FEES),
        ):
            with self.subTest(edit=edit), self.assertRaises(REJECT):
                p.panel(packet(line(**edit), line(B)), rows(), P, START, END)

    def test_panel_observation_must_be_recent_in_milliseconds_and_not_rollback(self):
        current = packet(line(), line(B))
        p.panel(current, rows(), P, START, MS + 36999)
        with self.assertRaises(REJECT):
            p.panel(current, rows(), P, START, MS + 37000)
        later = packet(line(read=SEC + 8), line(B, read=SEC + 8))
        updated = p.panel(later, rows(), P, START, MS + 8000)
        with self.assertRaises(REJECT):
            p.panel(current, updated, P, START, MS + 8100)
        with self.assertRaises(REJECT):
            p.panel(current, rows(), P, MS + 8000, MS + 8600)


class PackingCollection(unittest.TestCase):
    def test_waiver_or_charge_changes_ranking_but_not_sale_age(self):
        raw = p.c.compact([product(A, 2200), product(B)])
        public = p.collect(fixture.response(raw), P, "list", False)
        request = p.collect(fixture.response(raw), P, "cart", False)
        self.assertEqual(p.candidates(public, P, MS, END), [2])
        self.assertEqual(p.candidates(request, P, MS, END), [11, 2])
        for first, second, wanted in ((0, 0, [11, 2]), (1, 0, [2]), (1, 1001, [])):
            panel = p.panel(
                packet(line(A, first), line(B, second)), request, P, START, END
            )
            self.assertEqual(p.candidates(panel, P, MS, END), wanted)
        # Fee exactly offset by a further unit discount.
        discounted = product(A, 2200, unit=95300)
        discounted["prices"].update(price="95300", sale_price="95300")
        del discounted["price_html"]
        low = read(discounted)
        self.assertEqual(
            p.candidates([low, read(ordinary(B), "list", B)], P, MS, END), [11]
        )
        old = read(product(A, 0, regular_at=SEC + 1))
        self.assertEqual(p.candidates([old, public[1]], P, MS, END), [2])

    def test_final_second_of_sale_is_exclusive_even_for_a_matching_offer(self):
        entries = [read(product(item, end=SEC + 8), "cart", item) for item in (A, B)]
        data = packet(*(line(item, end=SEC + 8) for item in (A, B)))
        p.panel(data, entries, P, START, MS + 7999)
        with self.assertRaises(REJECT):
            p.panel(data, entries, P, START, MS + 8000)

    def test_sorted_projection_private_order_and_inclusive_candidate_boundaries(self):
        raw = p.c.compact([product(B, 1000, end=SEC + 14), product(A, end=SEC + 14)])
        fetch = fixture.response(raw)
        observed = p.collect(fetch, P, "list", False)
        fetch.assert_called_once_with(
            "/wp-json/wc/store/v1/products?include=2,11&per_page=2&_fields=id,sku,on_sale,prices,extensions"
        )
        self.assertEqual([x["item"] for x in observed], [11, 2])
        self.assertEqual(p.candidates(observed, P, MS + 999, MS + 8000), [11, 2])
        self.assertEqual(p.candidates(observed, P, MS + 1000, MS + 8000), [])
        self.assertEqual(p.candidates(observed, P, MS + 999, MS + 8001), [])
        self.assertEqual(p.candidates(observed, P | {"shipping": 2501}, MS, END), [])
        with self.assertRaises(ValueError):
            p.candidates(observed[:-1], P, MS, END)

    def test_no_partial_collection_wrong_target_or_duplicate_json(self):
        a, b = product(), product(B)
        raw = p.c.compact([a, b])
        for data in (
            [a],
            [b],
            [a, a],
            [a, b, b],
            [a, b | {"id": 33}],
            [a, b | {"id": True}],
            [a, b | {"sku": "other"}],
            {},
        ):
            with self.assertRaises(REJECT):
                p.collect(fixture.response(p.c.compact(data)), P, "list", False)
        for bad in (
            raw.replace(b'"packing":', b'"packing":100,"packing":'),
            raw.ljust(p.c.LIMIT + 1),
            raw[:-1],
            b"",
        ):
            with self.assertRaises(REJECT):
                p.collect(fixture.response(bad), P, "list", False)
        for mutation in (
            {"status": 206},
            {"size": len(raw) + 1},
            {"done": START - 1},
            {"done": START + p.n.AGE},
        ):
            with self.assertRaises(REJECT):
                p.collect(fixture.response(raw, **mutation), P, "list", False)
