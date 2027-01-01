"""Offline checks of the private list, public Store API projections and candidate rules."""

import html
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from tools import bouquet as b

BASE = 1900000000
T = BASE * 1000
BEGAN = T + 7100
DONE = T + 7900
ITEM = [11, "LEAD-B", 100000]
WATCH = [ITEM, [2, "LEAD-A", 101000]]
POLICY = {
    "origin": b.c.LAB,
    "watch": WATCH,
    "times": [BASE + 7, BASE + 12],
    "lead": 6,
    "until": BASE + 18,
    "shipping": 2500,
}
INSTANCE = "11223344-5566-4788-8999-012345678901"


def evidence(item=ITEM, **changes):
    return {
        "product": item[0],
        "sku": item[1],
        "unit": 97500,
        "instance": INSTANCE,
        "regular_at": BASE + 2,
        "read": BASE + 7,
        "end": BASE + 90,
    } | changes


def amount(price):
    return (
        f'<span class="woocommerce-Price-amount amount">{price}'
        '<span class="woocommerce-Price-currencySymbol" dir="auto">&#8361;</span></span>'
    )


def sale(previous="111,000", current="97,500"):
    return (
        f'<del aria-hidden="true">{amount(previous)}</del> '
        f'<span class="screen-reader-text">Original price was: {previous}&#8361;.</span>'
        f'<ins aria-hidden="true">{amount(current)}</ins>'
        f'<span class="screen-reader-text">Current price is: {current}&#8361;.</span>'
    )


def suffix(raw):
    return f'<data class="offerwatch-next" hidden value="{html.escape(raw)}"></data>'


def entry(item=ITEM, **edits):
    m = evidence(item, **edits)
    return {
        "id": item[0],
        "sku": item[1],
        "on_sale": True,
        "prices": {
            "currency_code": "KRW",
            "currency_minor_unit": 0,
            "price": "97500",
            "regular_price": "111000",
            "sale_price": "97500",
        },
        "extensions": {b.FIELD: m},
        "price_html": sale() + suffix(b.c.compact(m).decode()),
    }


def response(raw, *, began=BEGAN, done=DONE, status=200, size=None):
    return Mock(
        return_value=(raw, None),
        traffic=[[began, done, status, len(raw) if size is None else size]],
    )


def allowed(info, mode="api", stamp=DONE, item=ITEM, existing=(), created=T):
    state = {"mode": mode, "created": created, "policy": POLICY, "existing": existing}
    return b.qualifies(info, item, state, stamp)


class PrivatePolicy(unittest.TestCase):
    def test_schedule_and_authorized_limits_inclusive(self):
        b.validate(POLICY, T)
        top = POLICY | {
            "shipping": 0,
            "times": [BASE + 5 * i for i in range(1, 101)],
            "watch": [[i, f"item-{i}", 10**12 - 1] for i in range(1, 101)],
            "lead": 86400,
            "until": BASE + 30 * 86400,
        }
        b.validate(top, T)
        self.assertIn("&per_page=100&", b.path(top, "api"))
        for mutation in (
            {"times": top["times"] + [BASE + 505]},
            {"lead": 86401},
            {"watch": top["watch"] + [[101, "extra", 1]]},
            {"until": top["until"] + 1},
        ):
            with (
                self.subTest(field=next(iter(mutation))),
                self.assertRaises(ValueError),
            ):
                b.validate(top | mutation, T)

    def test_reject_extra_permissions_duplicate_identity_and_wrong_store(self):
        for change in (
            {"origin": "http://offerwatch.invalid"},
            {"origin": b.c.LAB + "/"},
            {"origin": "https://user@offerwatch.invalid"},
            {"coupon": "apply"},
            {"shipping": False},
            {"shipping": -1},
            {"lead": True},
            {"lead": 5},
            {"times": []},
            {"times": [BASE + 7, BASE + 11]},
            {"times": [BASE + 12, BASE + 7]},
            {"times": [True]},
            {"times": [BASE + 13]},
            {"until": BASE + 17},
            {"watch": []},
            {"watch": [ITEM, [11, "OTHER", 1]]},
            {"watch": [ITEM, [12, "lead-b", 1]]},
            {"watch": [[11, "BAD&sku", 1]]},
            {"watch": [[11, "LEAD-B", True]]},
            {"watch": [[0, "LEAD-B", 1]]},
            {"watch": [[11, "LEAD-B", 0]]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                b.validate(POLICY | change, T)

    def test_rejects_sku_unsupported_by_next_seller_proof(self):
        b.validate(POLICY | {"watch": [[11, "A_1-2", 100000]]}, T)
        with self.assertRaises(ValueError):
            b.validate(POLICY | {"watch": [ITEM, [2, "A.1", 100000]]}, T)

    def test_path_exposes_only_sorted_product_numbers_and_projection(self):
        expected = "/wp-json/wc/store/v1/products?include=2,11&per_page=2&_fields=id,sku,on_sale,prices"
        other = POLICY | {
            "watch": [[2, "OTHER", 99], [11, "PRIVATE", 89]],
            "lead": 10,
            "times": [BASE + 1],
            "shipping": 20,
        }
        b.validate(other, T)
        for mode, tail in (("tag", ",price_html"), ("api", ",extensions")):
            self.assertEqual(b.path(POLICY, mode), expected + tail)
            self.assertEqual(b.path(POLICY, mode), b.path(other, mode))
        for mode in (*b.DEFAULTS, *b.CONTROLS):
            self.assertEqual(
                b.path(POLICY, mode, lab=True), expected + ",price_html,extensions"
            )
        self.assertEqual([i[0] for i in WATCH], [11, 2])


class PriceHtml(unittest.TestCase):
    def test_korean_amount_sale_and_disabled_extension(self):
        self.assertEqual(b.markup(amount("1"), True), (False, 1, None))
        self.assertEqual(
            b.markup(amount("999,999,999,999"), True), (False, 999999999999, None)
        )
        self.assertEqual(b.markup(sale(), True), (True, 97500, None))
        korean = (
            entry()["price_html"]
            .replace("Original price was:", "정상가")
            .replace("Current price is:", "할인가")
        )
        self.assertEqual(b.markup(korean, True), (True, 97500, evidence()))
        self.assertEqual(b.markup(korean, False), (True, 97500, None))

    def test_mismatched_assistive_price_or_noncanonical_number_is_rejected(self):
        for raw in (
            sale().replace("was: 111,000", "was: 110,000"),
            sale().replace("is: 97,500", "is: 97,000"),
            sale(previous="97,500"),
            sale(previous="90,000"),
            sale(previous="111000"),
            sale(current="09,750"),
            sale(current="9,7500"),
            sale(current="0"),
            sale(current="９７,５００"),
            amount("1,000,000,000,000"),
            amount("1") + amount("1"),
            amount("1").replace("&#8361;", "$"),
            sale().replace('aria-hidden="true"', 'aria-hidden="false"', 1),
        ):
            with self.subTest(raw=raw[:75]), self.assertRaises(ValueError):
                b.markup(raw, True)

    def test_negative_or_signed_assistive_text_is_not_a_positive_amount(self):
        for mark in ("-", "−", "+", "－"):
            for label in ("was: ", "is: "):
                signed = sale().replace(label, label + mark)
                with (
                    self.subTest(mark=mark, label=label),
                    self.assertRaises(ValueError),
                ):
                    b.markup(signed, True)

    def test_regular_amount_is_limited_to_twelve_digits_in_tag_and_api(self):
        for prior in (999999999999, 1000000000000):
            item = entry()
            item["prices"]["regular_price"] = str(prior)
            item["price_html"] = item["price_html"].replace("111,000", f"{prior:,}")
            for mode in b.DEFAULTS:
                with self.subTest(mode=mode, prior=prior):
                    if prior < 10**12:
                        self.assertEqual(
                            b.row(item, ITEM, mode, BEGAN, DONE)["unit"], 97500
                        )
                    else:
                        with self.assertRaises(ValueError):
                            b.row(item, ITEM, mode, BEGAN, DONE)

    def test_suffix_is_unique_bound_to_sale_and_single_decoded_json(self):
        raw = b.c.compact(evidence()).decode()
        one = suffix(raw)
        for value in (
            one + sale(),
            sale() + one + one,
            sale() + one + "\n",
            amount("97,500") + one,
            sale() + suffix(html.escape(raw)),
            sale() + suffix(raw.replace('"sku":', '"sku":"bad","sku":')),
            sale() + suffix("[]"),
            sale() + suffix(" " * 2049),
            sale() + "<script>other()</script>",
        ):
            with self.subTest(value=value[-60:]), self.assertRaises(ValueError):
                b.markup(value, True)

    def test_markup_limit_counts_utf8_bytes_not_characters(self):
        raw = sale().replace("Current price is:", "가격")
        ok = raw.replace("가격", "가격" + " " * (8192 - len(raw.encode())))
        self.assertEqual(len(ok.encode()), 8192)
        self.assertEqual(b.markup(ok, True), (True, 97500, None))
        with self.assertRaises(ValueError):
            b.markup(ok.replace("가격", "가격 "), True)


class Candidate(unittest.TestCase):
    def test_api_and_tag_and_partial_views(self):
        product = entry()
        expected = {"item": 11, "sale": True, "unit": 97500, "offer": evidence()}
        for mode in b.DEFAULTS:
            self.assertEqual(b.row(product, ITEM, mode, BEGAN, DONE), expected)
        for mode in ("html", "remember", "sweep", "native"):
            self.assertEqual(
                b.row(product, ITEM, mode, BEGAN, DONE), expected | {"offer": None}
            )
        for mode, key in (("end", "end"), ("fresh", "regular_at")):
            info = b.row(product, ITEM, mode, BEGAN, DONE)
            self.assertEqual(info["offer"], {key: evidence()[key]})

    def test_api_inactive_or_absent_evidence_cannot_authorize(self):
        for missing in ({}, {b.FIELD: []}, {b.FIELD: None}):
            x = entry() | {"extensions": missing, "price_html": sale()}
            for mode in b.DEFAULTS:
                row = b.row(x, ITEM, mode, BEGAN, DONE)
                self.assertIsNone(row["offer"])
                self.assertFalse(allowed(row, mode))
        regular = entry() | {"on_sale": False, "price_html": amount("97,500")}
        for mode in (*b.DEFAULTS, *b.CONTROLS):
            info = b.row(regular, ITEM, mode, BEGAN, DONE)
            self.assertFalse(allowed(info, mode))

    def test_native_price_currency_and_sale_checks(self):
        for edit in (
            {"price": "097500"},
            {"sale_price": "97000"},
            {"regular_price": "97500"},
            {"regular_price": "97000"},
            {"currency_code": "USD"},
            {"currency_minor_unit": False},
            {"price": 97500},
            {"price": "97500.0"},
            {"price": "0"},
        ):
            item = entry()
            item["prices"].update(edit)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                b.row(item, ITEM, "api", BEGAN, DONE)
        with self.assertRaises(ValueError):
            b.row(entry() | {"on_sale": 1}, ITEM, "api", BEGAN, DONE)

    def test_evidence_must_match_offer_identity_amount_time_and_shape(self):
        for edit in (
            {"unit": 97000},
            {"product": 2},
            {"sku": "OTHER"},
            {"unit": True},
            {"instance": INSTANCE.upper() + "x"},
            {"instance": "11223344-5566-3788-8999-012345678901"},
            {"read": BASE + 6},
            {"read": BASE + 8},
            {"end": BASE + 7},
            {"regular_at": BASE + 8},
            {"command": "buy"},
            {"read": float(BASE + 7)},
        ):
            for mode in b.DEFAULTS:
                with self.subTest(edit=edit, mode=mode), self.assertRaises(ValueError):
                    b.row(entry(**edit), ITEM, mode, BEGAN, DONE)

    def test_recent_limit_includes_subsecond_age(self):
        for mode in b.DEFAULTS:
            r = b.row(entry(), ITEM, mode, BEGAN, T + 36999)
            self.assertEqual(r["offer"], evidence())
            with self.assertRaises(ValueError):
                b.row(entry(), ITEM, mode, BEGAN, T + 37000)
            with self.assertRaises(ValueError):
                b.row(entry(end=BASE + 8), ITEM, mode, BEGAN, T + 8000)

    def test_qualification_shipping_existing_start_and_lead_boundaries(self):
        row = b.row(entry(end=BASE + 14), ITEM, "api", BEGAN, DONE)
        self.assertTrue(allowed(row, stamp=T + 8000))
        self.assertFalse(allowed(row, stamp=T + 8001))
        self.assertTrue(allowed(row, created=T + 999))
        self.assertFalse(allowed(row, created=T + 1000))
        self.assertFalse(allowed(row, item=[11, "LEAD-B", 99999]))
        self.assertFalse(allowed(row, existing=[11]))
        self.assertTrue(allowed(row, existing=[2]))

    def test_only_the_documented_controls_relax_their_own_checks(self):
        for mode in (*b.DEFAULTS, *b.CONTROLS):
            old = b.row(entry(regular_at=BASE + 1), ITEM, mode, BEGAN, DONE)
            short = b.row(entry(end=BASE + 10), ITEM, mode, BEGAN, DONE)
            self.assertEqual(allowed(old, mode), mode not in ("api", "tag", "fresh"))
            self.assertEqual(allowed(short, mode), mode not in ("api", "tag", "end"))


class Collection(unittest.TestCase):
    def test_one_request_private_order_and_ids(self):
        raw = b.c.compact([entry(WATCH[1]), entry()])
        for mode in b.DEFAULTS:
            fetch = response(raw)
            items = b.collect(fetch, POLICY, mode)
            fetch.assert_called_once_with(b.path(POLICY, mode))
            self.assertEqual([x["item"] for x in items], [11, 2])
            self.assertEqual([x["offer"]["sku"] for x in items], ["LEAD-B", "LEAD-A"])

    def test_public_projection_alone_respects_private_priority_and_time(self):
        entries = [entry(WATCH[1]), entry()]
        for mode, omit in (("tag", "extensions"), ("api", "price_html")):
            for edit, expected in (
                ({}, [11, 2]),
                ({"end": BASE + 13}, [2]),
                ({"regular_at": BASE + 1}, [2]),
            ):
                entries[1] = entry(**edit)
                raw = b.c.compact(
                    [{k: v for k, v in item.items() if k != omit} for item in entries]
                )
                cohort = b.collect(response(raw), POLICY, mode)
                candidates = [
                    info["item"]
                    for info, item in zip(cohort, WATCH, strict=True)
                    if allowed(info, mode, item=item)
                ]
                self.assertEqual(candidates, expected)

    def test_normalized_woo_price_rows_reordered_under_one_hundred_item_policy(self):
        # These are saved normalized Woo rows, not an archived wire capture.
        result = json.loads(
            (
                Path(__file__).resolve().parents[1] / "results/bouquet-woo.json"
            ).read_text()
        )
        snapshot = next(
            r
            for r in result["records"]
            if r["name"] == "open-next-list" and len(r["rows"]) == 100
        )
        entries = []
        for row in snapshot["rows"]:
            prices = {k: row[k] for k in ("price", "regular_price", "sale_price")}
            entries.append(
                {
                    "id": row["id"],
                    "sku": row["sku"],
                    "on_sale": row["on_sale"],
                    "prices": prices
                    | {"currency_code": "KRW", "currency_minor_unit": 0},
                    "extensions": {b.FIELD: row["next"]},
                }
            )
        watch = [[v["id"], v["sku"], 100000] for v in reversed(entries)]
        self.assertEqual(len(watch), 100)
        policy = POLICY | {
            "watch": watch,
            "times": [snapshot["left"] // 1000],
            "until": snapshot["right"] // 1000 + 60,
        }
        b.validate(policy, result["signup"])
        fetch = response(
            b.c.compact(entries), began=snapshot["left"], done=snapshot["right"]
        )
        rows = b.collect(fetch, policy, "api")
        self.assertEqual([v["item"] for v in rows], [v[0] for v in watch])
        self.assertEqual(
            [v["offer"] for v in rows],
            [x["extensions"][b.FIELD] for x in reversed(entries)],
        )

    def test_reject_missing_extra_duplicate_or_unbound_products(self):
        a, c = entry(), entry(WATCH[1])
        for data in (
            [],
            {},
            [a],
            [c],
            [a, c, c],
            [a, a],
            [c, c],
            [a, c | {"id": True}],
            [a, c | {"sku": "lead-a"}],
            [a, c | {"id": 3}],
        ):
            with (
                self.subTest(kind=type(data), size=len(data)),
                self.assertRaises(ValueError),
            ):
                b.collect(response(b.c.compact(data)), POLICY, "api")

    def test_raw_duplicate_keys_encoding_and_body_limit(self):
        raw = b.c.compact([entry(), entry(WATCH[1])])
        at_limit = raw.ljust(b.c.LIMIT)
        self.assertEqual(len(b.collect(response(at_limit), POLICY, "api")), 2)
        for bad in (
            raw.replace(b'"sku":', b'"sku":"wrong","sku":', 1),
            raw.replace(b'"unit":', b'"unit":1,"unit":', 1),
            raw + b"\xff",
            raw[:-1],
            at_limit + b" ",
        ):
            with self.assertRaises(ValueError):
                b.collect(response(bad), POLICY, "api")

    def test_status_size_and_elapsed_are_independent(self):
        raw = b.c.compact([entry(), entry(WATCH[1])])
        for bad in (
            {"status": 304},
            {"status": 206},
            {"size": len(raw) + 1},
            {"done": BEGAN - 1},
            {"done": BEGAN + b.n.AGE},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                b.collect(response(raw, **bad), POLICY, "api")


if __name__ == "__main__":
    unittest.main()
