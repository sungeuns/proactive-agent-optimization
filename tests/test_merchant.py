"""Merchant-facing regressions. Every HTTP exchange stays on the lab's loopback sockets."""

import json
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch

from pao.core import MAX_AGE, encode
from pao.demo import offer
from pao.http import Lab, _request, bearer, signed


class MerchantTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = 1_800_000_000
        self.lab = Lab(folder.name, clock=lambda: self.now, auto=False)
        self.lab.__enter__()
        self.addCleanup(self.lab.__exit__)
        self.initial = offer(1, until=self.now + 7200)
        self.lab.publish(self.initial)

    def request(self, method, params, **headers):
        body = encode({"jsonrpc": "2.0", "method": method, "id": 7, "params": params})
        return _request(
            self.lab.store,
            "POST",
            "/mcp",
            body,
            {**bearer(self.lab.user_key), **headers},
        )

    def test_optional_stream_explicitly_unsupported(self):
        self.assertEqual(_request(self.lab.store, "GET", "/mcp")[0], 405)

    def test_discovery_and_quote_reader(self):
        legacy = self.lab.rpc("initialize")
        self.assertEqual(legacy["protocolVersion"], "2025-03-26")
        modern = self.lab.rpc("server/discover")
        self.assertEqual(modern["resultType"], "complete")
        self.assertEqual(modern["supportedVersions"], ["2026-07-28"])
        self.assertEqual(
            modern["_meta"]["io.modelcontextprotocol/serverInfo"], legacy["serverInfo"]
        )
        self.assertEqual(legacy["capabilities"], {"tools": {}, "events": {}})
        self.assertEqual(
            modern["capabilities"],
            {
                **legacy["capabilities"],
                "extensions": {"io.modelcontextprotocol/events": {}},
            },
        )
        for use_modern in (False, True):
            catalog = self.lab.rpc("tools/list", modern=use_modern)
            [tool] = catalog["tools"]
            self.assertEqual(tool["name"], "get_offer")
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertEqual(tool["inputSchema"]["required"], ["sku"])
            self.assertEqual(set(tool["outputSchema"]["required"]), set(self.initial))
            result = self.lab.rpc(
                "tools/call",
                {"name": "get_offer", "arguments": {"sku": "Q"}},
                modern=use_modern,
            )
            self.assertFalse(result["isError"])
            self.assertEqual(result["structuredContent"], self.initial)
            self.assertEqual(json.loads(result["content"][0]["text"]), self.initial)
            if use_modern:
                self.assertEqual(catalog["resultType"], "complete")
                self.assertEqual(catalog["cacheScope"], "private")
                self.assertEqual(catalog["ttlMs"], 0)
                self.assertEqual(result["resultType"], "complete")
        self.assertEqual(self.lab.counts["offer_reads"], 2)
        self.assertEqual(self.lab.publish(offer(2, 600000, until=self.now + 60)), 0)

    def test_tools_do_not_expose_unknown_expired_or_wrong_currency_quotes(self):
        params = {"name": "get_offer", "arguments": {"sku": "Q"}}
        for args in ({}, {"sku": ".."}, {"sku": "Q", "ceiling": 700000}, {"sku": 7}):
            with self.assertRaises(ValueError):
                self.lab.rpc("tools/call", {**params, "arguments": args})
        with self.assertRaises(ValueError):
            self.lab.rpc("tools/call", {**params, "name": "publish"})
        self.assertEqual(
            self.request("tools/call", params, Authorization="Bearer wrong")[0], 403
        )
        self.assertEqual(self.lab.counts["offer_reads"], 0)
        self.lab.publish(offer(2, until=self.now))
        self.lab.publish(offer(1, sku="USD", currency="USD", until=self.now + 60))
        for sku in ("missing", "Q", "USD"):
            result = self.lab.rpc(
                "tools/call", {"name": "get_offer", "arguments": {"sku": sku}}
            )
            self.assertTrue(result["isError"])
            self.assertNotIn("structuredContent", result)

    def test_modern_http_header_and_metadata_checks(self):
        params = {
            "name": "get_offer",
            "arguments": {"sku": "Q"},
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": {
                    "name": "client",
                    "version": "1",
                },
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        }
        headers = {
            "MCP-Protocol-Version": "2026-07-28",
            "Mcp-Method": "tools/call",
            "Mcp-Name": "get_offer",
            "Accept": "application/json, text/event-stream",
        }
        for key in ("Mcp-Method", "Mcp-Name", "MCP-Protocol-Version"):
            missing = dict(headers)
            del missing[key]
            status, result = self.request("tools/call", params, **missing)
            self.assertEqual((status, result["error"]["code"]), (400, -32020))
        status, result = self.request(
            "tools/call", params, **{**headers, "Mcp-Name": "other"}
        )
        self.assertEqual((status, result["error"]["code"]), (400, -32020))
        future = "2099-12-31"
        params["_meta"]["io.modelcontextprotocol/protocolVersion"] = future
        status, result = self.request(
            "tools/call", params, **{**headers, "MCP-Protocol-Version": future}
        )
        self.assertEqual((status, result["error"]["code"]), (400, -32022))
        self.assertEqual(self.lab.counts["offer_reads"], 0)

    def test_official_stop_shape_is_scoped_to_callback_and_grant(self):
        active = self.lab.watch(approved=True)
        other = self.lab.watch(approved=True)
        simple = self.lab.params(active, False)
        del simple["delivery"]["mode"]
        for invalid in (
            {"url": self.lab.callback + "/other"},
            {"url": self.lab.callback, "mode": None},
            {"url": self.lab.callback, "mode": "stream"},
            {"url": self.lab.callback, "secret": "unexpected"},
        ):
            with self.assertRaises(ValueError):
                self.lab.rpc(
                    "events/unsubscribe", {**simple, "delivery": invalid}, modern=True
                )
        invalid = self.lab.params(active)
        del invalid["delivery"]["mode"]
        with self.assertRaises(ValueError):
            self.lab.rpc("events/subscribe", invalid, modern=True)
        self.assertEqual(self.lab.publish(offer(2, 600000, until=self.now + 50)), 2)
        for _ in range(2):
            self.lab.rpc("events/unsubscribe", simple, modern=True)
        self.assertEqual([r["sub"] for r in self.lab.shop.ready()], [other])
        self.assertEqual(self.lab.publish(offer(3, 590000, until=self.now + 60)), 1)

    def test_event_name_mirror_must_match_before_state_change(self):
        from pao.http import CLIENT_CAPS, CLIENT_INFO, EVENTS_EXTENSION, MODERN, VERSION

        sid = self.lab.watch(approved=True)
        params = self.lab.params(sid, False)
        params["_meta"] = {
            VERSION: MODERN,
            CLIENT_INFO: {"name": "client", "version": "1"},
            CLIENT_CAPS: {"extensions": {EVENTS_EXTENSION: {}}},
        }
        for method in ("events/subscribe", "events/unsubscribe"):
            heads = {"MCP-Protocol-Version": MODERN, "Mcp-Method": method}
            for extra in ({}, {"Mcp-Name": "unrelated"}):
                code, reply = self.request(method, params, **{**heads, **extra})
                self.assertEqual((code, reply["error"]["code"]), (400, -32020))
        params["_meta"][CLIENT_CAPS]["extensions"] = None
        code, reply = self.request(method, params, **heads)
        self.assertEqual((code, reply["error"]["code"]), (400, -32602))
        self.assertEqual(self.lab.publish(offer(2, 650000, until=self.now + 60)), 1)

    def test_modern_event_methods_and_quote_verification(self):
        lab = self.lab
        [event] = lab.rpc("events/list", modern=True)["events"]
        self.assertEqual(event["name"], "offer.changed")
        sid = lab.agent.propose(
            self.initial,
            lab.callback,
            approved=True,
            ceiling=700000,
            kind="price",
            expires=self.now + 60,
        )
        result = lab.rpc("events/subscribe", lab.params(sid), modern=True)
        self.assertEqual(result["id"], sid)
        self.assertEqual(result["resultType"], "complete")
        self.assertEqual(lab.publish(offer(2, 600000, until=self.now + 60)), 1)
        [hint] = lab.shop.ready()
        ref = json.loads(hint["body"])["data"]
        self.assertEqual(set(ref), {"merchant", "sku", "version"})
        quote = lab.rpc(
            "tools/call",
            {"name": "get_offer", "arguments": {"sku": ref["sku"]}},
            modern=True,
        )["structuredContent"]
        self.assertEqual((quote["version"], quote["total"]), (ref["version"], 600000))
        lab.rpc("events/unsubscribe", lab.params(sid, False), modern=True)
        self.assertEqual(lab.shop.ready(), [])

    def test_signed_verification_accepts_other_success_status_and_checked_errors(self):
        receiver = self.lab.receiver.route

        def accepted(*args):
            status, echo = receiver(*args)
            self.assertEqual(status, 200)
            return 202, echo

        with patch.object(self.lab.receiver, "route", side_effect=accepted):
            sid = self.lab.watch(approved=True)
        for error, reason in [
            (TimeoutError(), "timeout"),
            (ValueError(), "challenge_failed"),
        ]:
            with patch.object(self.lab, "post_hint", side_effect=error):
                status, reply = self.request("events/subscribe", self.lab.params(sid))
            self.assertEqual(status, 200)
            self.assertEqual(
                reply["error"],
                {
                    "code": -32015,
                    "message": "CallbackEndpointError",
                    "data": {"reason": reason},
                },
            )
        for value in ([], {}, {"challenge": "wrong"}, {"challenge": "한글"}):
            with patch.object(self.lab, "post_hint", return_value=(202, value)):
                _, reply = self.request("events/subscribe", self.lab.params(sid))
            self.assertEqual(reply["error"]["code"], -32015)

    def test_non_json_acks_and_retry_use_http_status(self):
        self.lab.watch(approved=True)
        self.lab.publish(offer(2, until=self.now + 60))
        responses = iter(
            [(503, b"temporarily unavailable"), (202, b"accepted"), (204, b"")]
        )

        class PlainAck(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                status, body = next(responses)
                self.send_response(status)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        with patch.object(self.lab.receiver, "RequestHandlerClass", PlainAck):
            self.lab.flush()
            self.assertEqual(self.lab.shop.next_due(), self.now + 1)
            self.now += 1
            self.lab.flush()
            self.assertIsNone(self.lab.shop.next_due())
            self.lab.publish(offer(3, until=self.now + 60))
            self.lab.flush()
        with self.lab.shop.transaction() as db:
            rows = db.execute("SELECT state, attempts FROM outbox ORDER BY rowid")
            self.assertEqual(
                [tuple(r) for r in rows], [("accepted", 2), ("accepted", 1)]
            )
        self.assertEqual(self.lab.agent.receipts(), [])

    def test_actual_ack_bodies_do_not_expose_watch_outcome(self):
        self.lab.watch(approved=True, ceiling=500000)
        self.lab.watch(approved=True)
        self.lab.publish(offer(2, 600000, until=self.now + 60))
        for item in self.lab.shop.ready():
            body = item["body"].encode()
            headers = signed(
                item["secret"], item["sub"], item["event_id"], self.now, body
            )
            self.assertEqual(
                _request(self.lab.receiver, "POST", "/events", body, headers), (200, {})
            )
        self.assertEqual(len(self.lab.agent.receipts()), 1)

    def check_interruption(self, ttl, interrupt):
        for _ in range(2):
            self.lab.watch(approved=True, ttl=ttl)
        self.assertEqual(self.lab.publish(offer(2, 600000, until=self.now + 7200)), 2)
        first, second = self.lab.shop.ready()
        post = self.lab.post_hint

        def pause(*args):
            response = post(*args)
            interrupt(second["sub"])
            return response

        with patch.object(self.lab, "post_hint", side_effect=pause) as sent:
            self.lab.flush()
        self.assertEqual(sent.call_count, 1)
        self.assertEqual(
            [row["sub"] for row in self.lab.agent.receipts()], [first["sub"]]
        )
        self.assertIsNone(self.lab.shop.next_due())

    def test_cancel_during_previous_send(self):
        self.check_interruption(3600, self.lab.revoke)

    def test_expiry_during_previous_send(self):
        self.check_interruption(10, lambda sid: setattr(self, "now", self.now + 10))

    def test_event_age_during_previous_send(self):
        self.check_interruption(
            3600, lambda sid: setattr(self, "now", self.now + MAX_AGE)
        )
