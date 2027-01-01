"""Check the anonymous terms reader and lane boundaries without a database."""

import json
import tempfile
import unittest
from contextlib import contextmanager
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import beacon_terms as terms

VALUES = {
    "unit": 97500,
    "shipping": 2500,
    "stock": True,
    "sale": True,
    "start": 1798327827,
    "end": 1798327927,
}


def encode(values):
    return json.dumps(values, separators=(",", ":")).encode()


class Terms(unittest.TestCase):
    def test_only_the_fixed_anonymous_get(self):
        headers = Message()
        headers["Host"] = "offerwatch.invalid"
        headers["Accept"] = "application/json"
        headers["Cache-Control"] = "no-cache"
        headers["Accept-Encoding"] = "identity"
        path = terms.PATH
        self.assertTrue(terms.allowed("GET", path, headers))
        for method, route in (
            ("HEAD", path),
            ("POST", path),
            ("GET", path + "?other"),
            ("GET", path[:-1] + "2"),
            ("GET", terms.lab.CART),
            ("GET", terms.lab.HTML),
        ):
            self.assertFalse(terms.allowed(method, route, headers))
        for name in (
            "Cookie",
            "Authorization",
            "Cart-Token",
            "Nonce",
            "Content-Length",
            "Transfer-Encoding",
            "X-OW-Lab",
            "X-Forwarded-For",
            "Host",
        ):
            with self.subTest(header=name):
                headers[name] = "x"
                self.assertFalse(terms.allowed("GET", path, headers))
                del headers[name]
        self.assertFalse(terms.allowed("GET", path, headers))

    def test_router_is_scoped_and_skips_cart_bootstrap(self):
        source = terms.router()
        self.assertIn(f"$reads=['{terms.PATH}'];", source)
        self.assertIn("$writes=[];", source)
        for snippet in (
            "WP_HTTP_BLOCK_EXTERNAL",
            "hash_equals",
            "127.0.0.1",
            "require ABSPATH.'wp-settings.php';",
            "require __DIR__.'/beacon_terms.php';",
        ):
            self.assertIn(snippet, source)
        for snippet in (
            "cart/add-item",
            "/html/11",
            "rest_api_loaded()",
            "require $dir.'/swift-cart.php'",
        ):
            self.assertNotIn(snippet, source)

    def test_same_unit_reset_and_out_of_stock(self):
        for row in (
            VALUES,
            VALUES | {"stock": False},
            VALUES | {"shipping": 4000},
            VALUES | {"unit": 111000, "sale": False, "start": None, "end": None},
        ):
            self.assertEqual(terms.parse(encode(row)), row)
        self.assertEqual(len(encode(VALUES)), 91)

    def test_bad_types_incomplete_or_duplicate_facts(self):
        for fields in (
            {"sale": 1},
            {"stock": 1},
            {"unit": True},
            {"unit": -1},
            {"shipping": 0.0},
            {"shipping": 10**10},
            {"start": True},
            {"start": None},
            {"end": None},
            {"start": None, "end": None},
            {"end": VALUES["start"]},
            {"unknown": 1},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                terms.parse(encode(VALUES | fields))
        row = encode(VALUES)
        for raw in (
            None,
            b"",
            b"[]",
            b"{}",
            row + b" " * 192,
            row[:-1] + b',"stock":false}',
            row.decode(),
        ):
            with self.assertRaises(ValueError):
                terms.parse(raw)

    def test_one_request_and_no_token(self):
        server = SimpleNamespace(lab=(50101, "trial-cert.pem"))
        with patch.object(terms.lab.c, "HTTPS") as factory:
            fetch = factory.return_value
            fetch.return_value = encode(VALUES), None
            self.assertEqual(terms.read(server), (VALUES, 91))
            factory.assert_called_once_with(terms.lab.c.LAB, server.lab)
            fetch.assert_called_once_with(terms.PATH)
            fetch.return_value = encode(VALUES), "unexpected"
            with self.assertRaises(ValueError):
                terms.read(server)
            with self.assertRaises(ValueError):
                terms.read(SimpleNamespace(lab=None))

    def test_default_or_three_terms_lanes_keep_shop_resources_and_restore_patches(self):
        original = terms.lab.runtime.database
        resource = object()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            @contextmanager
            def database(*args):
                yield "fixture"

            @contextmanager
            def shop(cart, folder, regular):
                self.assertEqual(regular, ("cart", "html"))
                with terms.lab.runtime.database(root, None, None, {}) as _secret:
                    yield (resource, None, None, None, dict.fromkeys(regular), resource)

            @contextmanager
            def lane(dest, env, folder, generated):
                self.assertEqual(dest, root)
                self.assertEqual(generated.read_text(), terms.router())
                self.assertEqual(
                    (root / terms.SOURCE.name).read_bytes(), terms.SOURCE.read_bytes()
                )
                yield object()

            with (
                patch.object(terms.lab.runtime, "database", database),
                patch.object(terms.beacon_store, "store", shop),
                patch.object(terms, "lane", lane),
            ):
                for names in ((), terms.TERMS):
                    with terms.store(None, root, ("cart", "html", *names)) as result:
                        self.assertIs(result[0], resource)
                        self.assertIs(result[-1], resource)
                        self.assertEqual(
                            set(result[4]), {"cart", "html", "terms", *names}
                        )
                        self.assertEqual(len({result[4][n] for n in names}), len(names))
                    self.assertIs(terms.lab.runtime.database, database)
        self.assertIs(terms.lab.runtime.database, original)
