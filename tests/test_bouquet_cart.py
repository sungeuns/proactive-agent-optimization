"""Bouquet private quote and proof checks. No HTTP or TLS leaves this process."""

import unittest
from unittest.mock import Mock, call, patch

from tests.test_sprint import ADDRESS, MONEY, body
from tools import bouquet as b

NOW = 1798309811000
SEC = NOW // 1000
SKU = "LEAD-B"
SALE = "df07be39-1079-48d1-b21b-1c9eb56e8f54"
POLICY = {"origin": b.c.LAB, "item": [11, SKU, 100000], "shipping": 2500}
NONCE = "a" * 32
CART = b.sprint.CART


def proof(**changes):
    return {
        "product": 11,
        "sku": SKU,
        "unit": 97500,
        "instance": SALE,
        "regular_at": SEC - 4,
        "end": SEC + 16,
        "read": SEC,
    } | changes


def quote(fee=0, freight=2500, **changes):
    d = body(fee, freight)
    d["items"][0].update(
        prices=MONEY | {"price": "97500"}, extensions={b.FIELD: proof(**changes)}
    )
    return d


def empty(address):
    return {
        "items": [],
        "coupons": [],
        "errors": [],
        "billing_address": address,
        "shipping_address": address,
    }


def change(d, path, value):
    for key in path[:-1]:
        d = d[key]
    d[path[-1]] = value


class Receipt(unittest.TestCase):
    def read(self, d):
        return b.receipt(b.c.compact(d), POLICY, NOW, NOW + 1100)

    def test_inclusive_receipt_seconds(self):
        for sec in (SEC, SEC + 1):
            self.assertEqual(self.read(quote(read=sec)), proof(read=sec))

    def test_rejects_stale_future_foreign_and_incomplete(self):
        for fields in (
            {"read": SEC - 1},
            {"read": SEC + 2},
            {"read": True},
            {"regular_at": SEC + 1},
            {"end": SEC},
            {"unit": True},
            {"product": 10},
            {"sku": "LEAD-A"},
            {"unit": 97501},
            {"instance": SALE.upper()},
            {"unexpected": 0},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.read(quote(**fields))
        d = quote()
        d["items"][0]["extensions"][b.FIELD] = []
        with self.assertRaises(ValueError):
            self.read(d)

    def test_money_agrees_at_all_three_levels(self):
        for path, value in (
            (["prices", "price"], "097500"),
            (["prices", "price"], "97501"),
            (["prices", "price"], 97500),
            (["prices", "currency_code"], "JPY"),
            (["prices", "currency_minor_unit"], False),
            (["prices", "currency_minor_unit"], 1),
            (["totals", "line_total"], "97499"),
        ):
            d = quote()
            change(d["items"][0], path, value)
            with self.subTest(field=path, value=value), self.assertRaises(ValueError):
                self.read(d)


class PrivateCart(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.enterContext(patch.object(b.c, "millis", lambda: self.now))
        self.enterContext(
            patch.object(b.sprint.secrets, "token_hex", return_value=NONCE)
        )
        self.auth = Mock()
        self.start = empty({"country": "KR", "postcode": ""})
        self.update = empty(ADDRESS.copy())
        self.add = quote()
        self.repeat = quote()
        self.fetch = Mock(
            host="offerwatch.invalid",
            lab=None,
            ssl=None,
            traffic=[],
            side_effect=self.serve,
        )
        self.conn = self.enterContext(
            patch.object(b.c.http.client, "HTTPSConnection")
        ).return_value
        self.response = self.conn.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/json"
        self.headers = {
            "Cart-Token": "fresh-token",
            "Age": "0",
            "X-OfferWatch-Rates": NONCE,
        }
        self.response.getheader = self.headers.get

    def serve(self, path, key, payload):
        d, token = {
            CART: (self.start, "initial-token"),
            CART + "/update-customer": (self.update, "updated-token"),
            CART + "/add-item": (self.add, "added-token"),
        }[path]
        return b.c.compact(d), token

    def confirm(self, p=POLICY):
        self.response.read.return_value = b.c.compact(self.repeat)
        return b.confirm(self.fetch, p, self.auth)

    def test_guest_sequence_binding_and_recalculation(self):
        self.assertEqual(self.confirm(), ([97500, 2500, 0, 100000], proof()))
        address = ADDRESS | {"state": "", "city": ""}
        self.assertEqual(
            self.fetch.call_args_list,
            [
                call(CART, None, None),
                call(
                    CART + "/update-customer",
                    "initial-token",
                    {"shipping_address": address, "billing_address": address},
                ),
                call(CART + "/add-item", "updated-token", {"id": 11, "quantity": 1}),
            ],
        )
        self.assertEqual(self.auth.call_count, 4)
        self.conn.request.assert_called_once_with(
            "GET",
            CART,
            headers={
                "Cart-Token": "added-token",
                "Accept": "application/json",
                "Cache-Control": "no-cache, no-store",
                "X-OfferWatch-Check": NONCE,
            },
        )
        self.assertNotIn("token", str(self.fetch.traffic))
        self.conn.close.assert_called_once()

    def test_second_observation_can_be_newer(self):
        def step():
            if self.auth.call_count == 4:
                self.now += 1000

        self.auth.side_effect = step
        self.repeat = quote(read=SEC + 1)
        self.assertEqual(self.confirm()[1], proof(read=SEC + 1))

    def test_above_limit_skips_repeat_even_by_one(self):
        self.add = quote(fee=1)
        self.assertEqual(self.confirm(), ([97500, 2500, 1, 100001], proof()))
        self.assertEqual(self.auth.call_count, 3)
        self.conn.request.assert_not_called()

    def test_allowed_fee_and_free_shipping(self):
        self.add = self.repeat = quote(fee=2500, freight=0)
        self.add["shipping_rates"][0]["shipping_rates"][0]["method_id"] = (
            "free_shipping"
        )
        self.assertEqual(
            self.confirm(POLICY | {"shipping": 0})[0], [97500, 0, 2500, 100000]
        )

    def test_guest_and_grant_checked_before_each_read_or_write(self):
        for n in range(4):
            self.fetch.reset_mock()
            self.auth.side_effect = [None] * n + [ValueError("revoked")]
            with self.subTest(n=n), self.assertRaises(ValueError):
                self.confirm()
            self.assertEqual(self.fetch.call_count, n)
        self.conn.request.assert_not_called()

    def test_reject_existing_cart_and_address(self):
        for section, patches in (
            (self.start, {"items": [{"id": 11}]}),
            (self.start, {"coupons": ["X"]}),
            (self.start, {"shipping_address": ADDRESS}),
            (self.update, {"billing_address": ADDRESS | {"city": "extra"}}),
            (self.update, {"errors": ["invalid"]}),
        ):
            with (
                self.subTest(patches=patches),
                patch.dict(section, patches),
                self.assertRaises(ValueError),
            ):
                self.confirm()
        self.conn.request.assert_not_called()

    def test_changed_or_wrong_shipping_rejected(self):
        self.add = quote(freight=2501)
        with self.assertRaises(ValueError):
            self.confirm()
        self.conn.request.assert_not_called()
        self.add = quote()
        for d in (
            quote(freight=2499),
            quote(fee=1),
            quote(end=SEC + 30),
            quote(regular_at=SEC - 3),
            quote(instance="bf07be39-1079-48d1-b21b-1c9eb56e8f54"),
        ):
            self.repeat = d
            with (
                self.subTest(order=d["totals"]["total_price"]),
                self.assertRaises(ValueError),
            ):
                self.confirm()

    def test_full_validation_applies_before_and_after(self):
        for path, value in (
            (["items", 0, "id"], 12),
            (["items", 0, "sku"], "LEAD-C"),
            (["items", 0, "quantity"], True),
            (["items", 0, "type"], "variable"),
            (["items", 0, "is_in_stock"], False),
            (["shipping_address", "postcode"], "99999"),
            (["shipping_rates", 0, "shipping_rates", 0, "selected"], False),
            (["shipping_rates", 0, "shipping_rates", 0, "price"], "2400"),
            (["shipping_rates", 0, "shipping_rates", 0, "method_id"], "local_pickup"),
            (["items_count"], 2),
            (["totals", "total_price"], "99999"),
            (["totals", "total_tax"], "1"),
            (["coupons"], ["X"]),
            (["fees"], [{"totals": MONEY | {"total": "99", "total_tax": "0"}}]),
        ):
            invalid = quote()
            change(invalid, path, value)
            for phase in ("add", "repeat"):
                self.add = self.repeat = quote()
                setattr(self, phase, invalid)
                with (
                    self.subTest(path=path, phase=phase),
                    self.assertRaises(ValueError),
                ):
                    self.confirm()

    def test_response_must_attest_to_current_nonce(self):
        for name, value in [
            ("Age", "1"),
            ("Cart-Token", ""),
            ("X-OfferWatch-Rates", "other"),
        ]:
            with (
                self.subTest(header=name),
                patch.dict(self.headers, {name: value}),
                self.assertRaises(ValueError),
            ):
                self.confirm()
        self.response.status = 302
        with self.assertRaises(ValueError):
            self.confirm()
        self.assertEqual(self.conn.close.call_count, 4)


class LabTransport(unittest.TestCase):
    def test_split_oracles_share_counts_but_not_cart_headers(self):
        public = Mock(traffic=[], return_value=(b"[]", None))
        cart = Mock(
            traffic=[],
            host="offerwatch.invalid",
            ssl=object(),
            lab=(5443, "cart.pem"),
            return_value=(b"{}", "session"),
        )
        with patch.object(b.c, "HTTPS", side_effect=[public, cart]) as https:
            lab = b.Lab(b.c.LAB, ["4443", "public.pem", "5443", "cart.pem"])
        self.assertEqual(
            https.call_args_list,
            [call(b.c.LAB, (4443, "public.pem")), call(b.c.LAB, (5443, "cart.pem"))],
        )
        target = b.c.API + "products?include=11&per_page=1"
        self.assertEqual(lab(target), (b"[]", None))
        lab(CART, None, None)
        lab(CART + "/add-item", "session", {"id": 11, "quantity": 1})
        public.assert_called_once_with(target)
        self.assertEqual(cart.call_count, 2)
        self.assertIs(lab.traffic, public.traffic)
        self.assertIs(lab.traffic, cart.traffic)
        self.assertEqual((lab.host, lab.ssl, lab.lab), (cart.host, cart.ssl, cart.lab))

    def test_lab_origin_and_port_are_limited(self):
        for origin, port in [
            ("https://other.invalid", 4443),
            (b.c.LAB, 1023),
            (b.c.LAB, 65536),
        ]:
            with self.subTest(origin=origin, port=port), self.assertRaises(ValueError):
                b.Lab(origin, [port, "unused", 5443, "unused"])
