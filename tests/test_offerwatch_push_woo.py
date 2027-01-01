"""Set OFFERWATCH_WOO_LIVE=1 to run the private local WordPress fixture."""

import hmac
import json
import os
import secrets
import time
import unittest
import uuid
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from queue import Queue
from threading import Thread
from urllib.parse import urlsplit

from optional.offerwatch_push_woo import shop, valid


def config(port):
    return {
        "url": f"http://127.0.0.1:{port}/webhooks/woocommerce",
        "secret": secrets.token_hex(32),
        "token": secrets.token_hex(32),
    }


class LocalStore(unittest.TestCase):
    def test_fixture_only_accepts_loopback_and_distinct_secrets(self):
        settings = config(12345)
        self.assertTrue(valid(settings))
        self.assertTrue(valid(dict(settings, stock=False)))
        self.assertTrue(valid(dict(settings, stock=False, price=700000)))
        for value in [
            config(80),
            config(65536),
            dict(settings, secret="short"),
            dict(settings, secret=settings["token"]),
            dict(settings, token=settings["token"] + "\n"),
            dict(settings, stock=0),
            dict(settings, stock="false"),
            dict(settings, stock=True, price=False),
            dict(settings, price=0),
            dict(settings, price=800000, extra="bad"),
            dict(settings, url=settings["url"] + "?query"),
            dict(settings, url=settings["url"].replace("127.0.0.1", "localhost")),
            dict(
                settings,
                url=settings["url"].replace("127.0.0.1", "127.0.0.1@shop.invalid"),
            ),
        ]:
            with self.assertRaises(ValueError), shop(value):
                self.fail("invalid fixture settings")

    @unittest.skipUnless(
        os.getenv("OFFERWATCH_WOO_LIVE") == "1",
        "requires local WooCommerce archives and runtime",
    )
    def test_real_product_saves_and_authenticated_quotes(self):
        events = Queue()

        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                events.put((self.path, raw, self.headers["X-OfferWatch-Signature"]))
                self.send_response(204)
                self.end_headers()

        server = HTTPServer(("127.0.0.1", 0), Receiver)
        self.addCleanup(server.server_close)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        settings = dict(config(server.server_port), price=790000, stock=False)
        with shop(settings) as (info, change):
            url = urlsplit(info["url"])

            def read(token, status=200):
                with closing(HTTPConnection("127.0.0.1", url.port, timeout=8)) as conn:
                    conn.request("GET", url.path, headers={"X-OfferWatch-Token": token})
                    reply = conn.getresponse()
                    self.assertEqual(reply.status, status)
                    return json.loads(reply.read())

            quote = {
                "product_id": info["product_id"],
                "currency": "KRW",
                "price": 790000,
                "stock": False,
            }
            self.assertNotIn("price", read("wrong", 401))
            self.assertEqual(read(settings["token"]), quote)
            self.assertTrue(events.empty())
            seen = set()
            for update in [
                {"stock": True},
                {"price": 750000, "stock": False},
                {"price": 740000, "stock": True},
                {"price": 700001},
                {"price": 700000},
                {"stock": False},
                {"stock": True},
            ]:
                earliest = int(time.time())
                self.assertEqual(change(update), {"ok": True})
                path, raw, signature = events.get(timeout=3)
                self.assertEqual(path, "/webhooks/woocommerce")
                self.assertEqual(
                    signature,
                    hmac.digest(settings["secret"].encode(), raw, "sha256").hex(),
                )
                event = json.loads(raw)
                self.assertEqual(event.keys(), {"product_id", "event_id", "timestamp"})
                self.assertEqual(event["product_id"], info["product_id"])
                self.assertIs(type(event["timestamp"]), int)
                self.assertLessEqual(earliest, event["timestamp"])
                self.assertLessEqual(event["timestamp"], int(time.time()))
                self.assertEqual(uuid.UUID(event["event_id"]).version, 4)
                self.assertNotIn(event["event_id"], seen)
                seen.add(event["event_id"])
                quote.update(update)
                self.assertEqual(read(settings["token"]), quote)
                self.assertTrue(events.empty())
            self.assertEqual(change({"price": 700000}), {"ok": True})
            self.assertTrue(events.empty())
