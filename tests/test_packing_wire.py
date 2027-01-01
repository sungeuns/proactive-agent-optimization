"""Use the HTTP client parser with in-memory responses and no network access."""

import http.client
import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from tools import packing_wire as wire

PACK = "X-OfferWatch-Packing"
CHECK = "X-OfferWatch-Check"
RATES = "X-OfferWatch-Rates"
CART = "/wp-json/wc/store/v1/cart"
UPDATE = CART + "/update-customer"
LIST = "/wp-json/wc/store/v1/products?include=10,11"
ADD = CART + "/add-item"
ADDRESS = {"shipping_address": {"country": "KR"}, "billing_address": {"country": "KR"}}
ITEM = {"id": 10, "quantity": 1}
KEY = "synthetic-token.1_a=="
NEXT = "synthetic-token.2_b=="
ORIGIN = "https://shop.example"


class PackingWire(unittest.TestCase):
    def setUp(self):
        self.dial = self.enterContext(patch.object(wire.socket, "create_connection"))
        self.ssl = self.enterContext(patch.object(wire.c.ssl, "create_default_context"))
        self.connect = self.enterContext(
            patch.object(wire.http.client, "HTTPSConnection")
        )
        self.clock = self.enterContext(
            patch.object(wire.c, "millis", return_value=4900)
        )
        self.connections = []
        self.requests = []
        self.connect.side_effect = self.new_connection
        self.client = wire.HTTPS(ORIGIN)
        self.status = 200
        self.body = b'{"items":[]}'
        self.patch = {}
        self.duplicates = []
        self.read_limit = None

    def new_connection(self, host, *, context, timeout):
        self.assertEqual(timeout, 5)
        conn = Mock()
        self.connections.append(conn)

        def request(method, path, body=None, headers=None):
            self.requests.append((host, method, path, body, dict(headers)))

        conn.request.side_effect = request
        conn.getresponse.side_effect = self.response
        return conn

    def response(self):
        _, method, _, _, headers = self.requests[-1]
        fields = {"Content-Type": "application/json; charset=UTF-8", "Cart-Token": NEXT}
        if PACK in headers:
            fields.update(
                {
                    PACK: headers[PACK],
                    "Cache-Control": "no-cache, must-revalidate, max-age=0, no-store, private",
                    "Vary": "Accept-Encoding, x-offerwatch-packing",
                }
            )
        if CHECK in headers:
            fields[RATES] = headers[CHECK]
        fields.update(self.patch)
        lines = [f"HTTP/1.1 {self.status} test"]
        for name, value in [*fields.items(), *self.duplicates]:
            if value is not None:
                lines.append(f"{name}: {value}")
        raw = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + self.body
        sock = SimpleNamespace(makefile=lambda *a, **kw: io.BytesIO(raw))
        res = http.client.HTTPResponse(sock, method=method)
        res.begin()
        self.read_limit = Mock(wraps=res.read)
        res.read = self.read_limit
        return res

    def invoke(self, confirm):
        return self.client.again(KEY) if confirm else self.client(UPDATE, KEY, ADDRESS)

    def rejects(self, confirm):
        count = len(self.requests)
        traffic = list(self.client.traffic)
        with self.assertRaises((ValueError, http.client.HTTPException)):
            self.invoke(confirm)
        self.assertEqual(len(self.requests), count + 1)
        self.connections[-1].close.assert_called_once()
        self.assertEqual(self.client.traffic, traffic)

    def test_only_two_steps_opt_in_and_get_challenges_match(self):
        self.assertIsInstance(self.client, wire.c.HTTPS)
        self.client(LIST)
        self.client(CART)
        self.assertEqual(self.invoke(False), (self.body, NEXT))
        self.client(ADD, NEXT, ITEM)
        self.assertEqual(self.client.again(NEXT), (self.body, NEXT))
        self.client(CART)
        self.dial.assert_not_called()
        self.assertEqual(
            [i[1:3] for i in self.requests],
            [
                ("GET", LIST),
                ("GET", CART),
                ("POST", UPDATE),
                ("POST", ADD),
                ("GET", CART),
                ("GET", CART),
            ],
        )
        for j, (host, _, _, body, headers) in enumerate(self.requests):
            self.assertEqual(host, "shop.example")
            self.assertNotIn("Cookie", headers)
            self.assertNotIn("Authorization", headers)
            self.assertNotIn(RATES, headers)
            self.assertEqual(headers["Accept"], "application/json")
            if j in (2, 4):
                self.assertRegex(headers[PACK], r"^[0-9a-f]{32}$")
                self.assertEqual(headers["Cache-Control"], "no-cache, no-store")
            else:
                self.assertNotIn(PACK, headers)
                self.assertEqual(headers["Cache-Control"], "no-cache")
            if j == 4:
                self.assertEqual(headers[PACK], headers[CHECK])
            else:
                self.assertNotIn(CHECK, headers)
            if j in (2, 3):
                self.assertEqual(body, wire.c.compact(ADDRESS if j == 2 else ITEM))
                self.assertEqual(headers["Content-Type"], "application/json")
            else:
                self.assertIsNone(body)
                self.assertNotIn("Content-Type", headers)
            self.assertEqual(
                headers.get("Cart-Token"), {2: KEY, 3: NEXT, 4: NEXT}.get(j)
            )
        self.assertNotEqual(self.requests[2][4][PACK], self.requests[4][4][PACK])
        self.assertEqual(self.client.traffic, [[4900, 4900, 200, len(self.body)]] * 6)
        for connection in self.connections:
            connection.close.assert_called_once()

    def test_challenges_are_not_reused_across_requests_or_retries(self):
        with patch.object(
            wire.secrets, "token_hex", side_effect=[x * 32 for x in "abcd"]
        ) as make:
            self.invoke(False)
            self.patch = {PACK: "a" * 32}
            self.rejects(False)
            self.patch = {}
            self.invoke(True)
            self.patch = {RATES: "c" * 32}
            self.rejects(True)
        self.assertEqual(make.call_args_list, [call(16)] * 4)
        self.assertEqual([r[4][PACK] for r in self.requests], [x * 32 for x in "abcd"])
        self.assertEqual(len(self.client.traffic), 2)

    def test_cache_controls_have_to_be_distinct_directives(self):
        for value in (
            None,
            "",
            "private",
            "no-store",
            "public, no-store",
            "private, no-store, public",
            "x-private, no-store",
            "private, no-store-later",
            'private="Content-Type", no-store',
            "private, no-store=1",
            'ext="other, private, no-store, other"',
            'no-store, ext="value, private, tail"',
            'no-store, private, x="broken',
        ):
            self.patch = {"Cache-Control": value}
            for confirm in (False, True):
                with self.subTest(control=value, confirm=confirm):
                    self.rejects(confirm)
        self.patch = {
            "Cache-Control": 'max-age=0, PrIvAtE, ext="x, y"',
            "Vary": "Origin",
            "Age": "0",
        }
        self.duplicates = [
            ("cache-control", "NO-STORE"),
            ("vary", "Accept-Encoding, X-OFFERWATCH-PACKING"),
        ]
        self.assertEqual(self.invoke(True), (self.body, NEXT))

    def test_missing_and_malformed_headers_are_unusable(self):
        bad = {
            "Age": ("1", "-1", "00", "0, 0", ""),
            "Vary": (
                None,
                "",
                "*",
                "X-OfferWatch-Check",
                "X-OfferWatch-Packing-Extra",
                "*, X-OfferWatch-Packing",
            ),
            "Content-Type": (
                None,
                "text/html",
                "application/json-patch+json",
                "application/json, text/plain",
                "application/json; charset=UTF-8, text/html",
            ),
            "Cart-Token": (None, "", " ", "x y", "token,token", "a" * 4097),
            PACK: (None, "", "not-a-challenge", "a" * 32 + ", " + "a" * 32),
            RATES: (None, "", "wrong"),
        }
        for name, values in bad.items():
            for value in values:
                self.patch = {name: value}
                for confirm in (True,) if name == RATES else (False, True):
                    with self.subTest(
                        name=name, confirm=confirm, value=str(value)[:45]
                    ):
                        self.rejects(confirm)
                        self.read_limit.assert_not_called()

    def test_exactly_one_token_nonce_and_content_type(self):
        nonce = "6" * 32
        self.patch = {"Age": "0"}
        with patch.object(wire.secrets, "token_hex", return_value=nonce):
            for k, v in (
                ("cart-token", NEXT),
                ("CONTENT-TYPE", "application/json"),
                ("age", "0"),
                (PACK.lower(), nonce),
                (RATES.lower(), nonce),
            ):
                self.duplicates = [(k, v)]
                with self.subTest(key=k):
                    self.rejects(True)

    def test_only_200_no_redirect_or_automatic_retry(self):
        self.patch = {"Location": "https://elsewhere.example"}
        for code in (201, 204, 301, 302, 304, 307, 403, 429, 500):
            self.status = code
            for confirm in (False, True):
                with self.subTest(code=code, confirm=confirm):
                    self.rejects(confirm)

    def test_bounded_complete_body_and_recorded_local_times(self):
        self.body = b""
        self.rejects(True)
        self.body = b"x" * (wire.c.LIMIT + 20)
        self.rejects(False)
        self.read_limit.assert_called_once_with(wire.c.LIMIT + 1)
        self.body = b"{}"
        self.patch = {"Content-Length": "8"}
        self.rejects(True)
        self.body = b" " * (wire.c.LIMIT - 2) + b"{}"
        self.patch = {"Content-Length": str(wire.c.LIMIT)}
        self.clock.side_effect = [100, 146]
        self.assertEqual(self.invoke(False), (self.body, NEXT))
        self.read_limit.assert_called_once_with(wire.c.LIMIT + 1)
        self.assertEqual(self.client.traffic, [[100, 146, 200, wire.c.LIMIT]])

    def test_local_failure_never_opens_a_connection(self):
        for bad in (None, True, "", "x" * 4097, "x\ry", "key key"):
            for invoke in (
                lambda k: self.client(UPDATE, k, ADDRESS),
                self.client.again,
            ):
                with self.assertRaises(ValueError):
                    invoke(bad)
        for payload in (None, {}, False, "data"):
            with self.assertRaises(ValueError):
                self.client(UPDATE, KEY, payload)
        with self.assertRaises(ValueError):
            self.client(UPDATE, KEY, ADDRESS, html=True)
        self.connect.assert_not_called()
        self.assertFalse(self.client.traffic)

    def test_lab_routing_uses_separate_pinned_contexts_and_shared_traffic(self):
        public, private = Mock(), Mock()
        self.ssl.side_effect = [public, private]
        lab = wire.Lab(wire.c.LAB, ["8081", "list.crt", "8082", "cart.crt"])
        self.assertIs(lab.ssl, private)
        self.assertIs(lab.traffic, lab.cart.traffic)
        self.assertIs(lab.traffic, lab.public.traffic)
        self.assertIs(type(lab.public), wire.c.HTTPS)
        self.assertIs(type(lab.cart), wire.HTTPS)
        lab(LIST)
        lab(CART)
        lab(UPDATE, KEY, ADDRESS)
        lab(ADD, KEY, ITEM)
        lab.again(KEY)
        self.assertEqual(
            self.dial.call_args_list,
            [call(("127.0.0.1", p), timeout=5) for p in (8081, 8082, 8082, 8082, 8082)],
        )
        public.wrap_socket.assert_called_once_with(
            self.dial.return_value, server_hostname="offerwatch.invalid"
        )
        self.assertEqual(private.wrap_socket.call_count, 4)
        self.assertEqual(len(lab.traffic), 5)
        self.assertEqual(
            [PACK in r[4] for r in self.requests], [False, False, True, False, True]
        )
        self.assertEqual(
            [CHECK in r[4] for r in self.requests], [False, False, False, False, True]
        )
        with self.assertRaises(ValueError):
            wire.Lab(ORIGIN, [8081, "one", 8082, "two"])

    def test_tls_failure_closes_socket_without_fallback(self):
        lab = wire.HTTPS(wire.c.LAB, (1234, "test.pem"))
        lab.ssl.wrap_socket.side_effect = OSError("TLS unavailable")
        with self.assertRaises(OSError):
            lab.again(KEY)
        self.dial.return_value.close.assert_called_once()
        self.connections[0].close.assert_called_once()
        self.assertFalse(self.requests)
        self.assertFalse(lab.traffic)
