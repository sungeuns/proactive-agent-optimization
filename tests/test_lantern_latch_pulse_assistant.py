"""Exercise the assistant against temporary, independent local watch databases."""

import json
import shutil
import unittest
from io import BytesIO
from unittest.mock import patch

from tests import test_lantern_latch_pulse_continuous as fixtures
from tests.test_lantern_latch_pulse_local import CAPS, HIGH, LOW, SHOP, START, A, B
from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_assistant as assistant
from tools import lantern_latch_pulse_continuous as live

NAME = "check_saved_price_alerts"
CLIENT = {"name": "offline-test", "version": "1"}
MODERN = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": CLIENT,
    "io.modelcontextprotocol/clientCapabilities": {},
}


class Assistant(unittest.TestCase):
    setUp = fixtures.Continuous.setUp
    quotes = fixtures.Continuous.quotes
    capture = fixtures.Continuous.capture
    follow = fixtures.Continuous.follow
    visit = fixtures.Continuous.visit

    def begin(self, totals=HIGH, caps=CAPS):
        fixtures.Continuous.begin(self, totals, caps)
        self.reader = assistant.Reader(self.source, self.device, SHOP)

    def private(self, reply):
        body = json.dumps(reply, ensure_ascii=False)
        for value in (self.source.name, self.device.name, SHOP, A, B, *LOW, CAPS[A]):
            self.assertNotIn(str(value), body)

    def check(self, status):
        def snapshot():
            return {f.name: f.read_bytes() for f in self.device.parent.iterdir()}

        before = snapshot()
        result = self.reader.check()
        self.assertEqual(snapshot(), before)
        self.assertEqual(set(result), {"status", "sample", "may_display"})
        self.assertEqual(result["status"], status)
        self.assertIs(result["sample"], False)
        self.assertIs(result["may_display"], False)
        self.private(result)

    def test_preview_neither_advances_nor_consumes_watches(self):
        self.begin()
        self.check("no_match")
        self.capture(1, LOW)
        self.check("needs_verification")
        self.assertEqual(self.follow()["status"], "updated")
        self.check("needs_verification")
        self.assertEqual(self.visit()["status"], "accepted")
        self.check("no_match")
        self.capture(2)
        self.capture(3, LOW)
        self.check("needs_verification")
        live.withdraw(self.device)
        self.check("unavailable")

    def test_existing_low_price_and_unwatched_drop_do_not_trigger(self):
        self.begin((LOW[0], HIGH[1]), {A: CAPS[A]})
        self.capture(1, LOW)
        self.check("no_match")

    def test_undated_and_expired_matches_are_uncertain(self):
        self.begin()
        self.capture(1, LOW, ends=(None, None))
        self.check("uncertain")
        self.capture(2, LOW, ends=(5, 5))
        self.check("needs_verification")
        self.now = START + 5000
        self.check("uncertain")

    def test_unknown_crossing_after_history_loss(self):
        self.begin()
        for sec in range(1, live.LIMIT + 2):
            self.capture(sec, (CAPS[A] - sec, HIGH[1]))
        self.check("uncertain")
        self.assertEqual(self.follow()["unknown"], [A])
        self.check("uncertain")

    def test_recheck_freshness_and_integrity_on_every_call(self):
        self.begin()
        self.capture(1, LOW)
        for self.now in (START, START + 1001 + live.AGE_MS):
            self.check("unavailable")
        self.capture(92, LOW)
        self.check("needs_verification")
        with p.locked(self.source, live.ROLE) as state:
            state["history"][A][1][0][0] -= 1
        self.check("unavailable")

    def test_identical_replacement_is_not_the_original_file(self):
        self.begin()
        self.capture(1, LOW)
        for path in (self.device, self.source):
            with self.subTest(path=path):
                self.reader = assistant.Reader(self.source, self.device, SHOP)
                self.check("needs_verification")
                copy = path.with_suffix(".new")
                shutil.copy2(path, copy)
                copy.replace(path)
                self.check("unavailable")

    def test_unsafe_permissions_and_broken_device(self):
        self.begin()
        self.device.chmod(0o644)
        self.check("unavailable")
        self.device.chmod(0o600)
        self.device.write_bytes(b"not a database")
        self.check("unavailable")

    def test_corrupt_pending_total_cannot_trigger_a_match(self):
        self.begin()
        self.capture(1, LOW)
        self.follow()
        with p.locked(self.device, "agent") as watch:
            watch["pending"][A]["total"] -= 1
        self.check("unavailable")

    def rpc(self, method, **params):
        request = {"jsonrpc": "2.0", "method": method, "id": 7, "params": params}
        reply = self.session.handle(request)
        self.assertEqual((reply["jsonrpc"], reply["id"]), ("2.0", 7))
        self.private(reply)
        return reply

    def test_legacy_and_modern_clients_share_one_read_only_tool(self):
        self.begin()
        self.capture(1, LOW)
        for modern in (False, True):
            with self.subTest(modern=modern):
                self.session = assistant.Session(self.reader, "ko")
                meta = {"_meta": MODERN} if modern else {}
                if modern:
                    info = self.rpc("server/discover", **meta)["result"]
                    self.assertIn("2026-07-28", info["supportedVersions"])
                else:
                    info = self.rpc(
                        "initialize",
                        protocolVersion="2025-11-25",
                        capabilities={},
                        clientInfo=CLIENT,
                    )["result"]
                    self.assertEqual(info["protocolVersion"], "2025-11-25")
                    notice = {"jsonrpc": "2.0", "method": "notifications/initialized"}
                    self.assertIsNone(self.session.handle(notice))
                catalog = self.rpc("tools/list", **meta)["result"]
                if modern:
                    self.assertEqual(
                        (catalog["cacheScope"], catalog["ttlMs"]), ("private", 0)
                    )
                [tool] = catalog["tools"]
                self.assertEqual(tool["name"], NAME)
                self.assertIn("가격 알림", tool["description"])
                self.assertIs(tool["annotations"]["readOnlyHint"], True)
                self.assertEqual(tool["inputSchema"]["properties"], {})
                self.assertIs(tool["inputSchema"]["additionalProperties"], False)
                result = self.rpc("tools/call", name=NAME, arguments={}, **meta)[
                    "result"
                ]
                self.assertFalse(result.get("isError"))
                self.assertEqual(result["structuredContent"], self.reader.check())
                self.assertEqual(
                    json.loads(result["content"][0]["text"]),
                    result["structuredContent"],
                )

    def test_malformed_calls_never_read_or_echo_private_input(self):
        self.begin()
        self.session = assistant.Session(self.reader, "ko")
        self.rpc("server/discover", _meta=MODERN)
        with patch.object(self.reader, "check") as check:
            args = {"path": str(self.device), "sku": A, "cap": CAPS[A]}
            result = self.rpc("tools/call", name=NAME, arguments=args, _meta=MODERN)
            self.assertTrue(result["result"]["isError"])
            self.assertIn("error", self.rpc(self.source.name, _meta=MODERN))
            check.assert_not_called()

    def test_stdio_rejects_duplicate_keys_and_labels_sample_results(self):
        call = {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"_meta": MODERN, "name": NAME},
        }
        line = p.encode(call) + b"\n"
        malformed = line.replace(b'"id":9', b'"id":"agent.db","id":9')
        out = BytesIO()
        assistant.serve(
            assistant.Session(assistant.Sample(), "ko"), BytesIO(malformed + line), out
        )
        error, reply = map(json.loads, out.getvalue().splitlines())
        self.assertEqual(error["error"]["code"], -32700)
        self.private(error)
        self.assertEqual(
            reply["result"]["structuredContent"],
            {
                "status": "needs_verification",
                "sample": True,
                "may_display": False,
            },
        )
