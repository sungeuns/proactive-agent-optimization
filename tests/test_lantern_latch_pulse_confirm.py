"""One human decision per read, with simulated clients and temporary watch files."""

import json
import unittest
from unittest.mock import Mock, patch

from tests import test_lantern_latch_pulse_continuous as fixtures
from tests.test_lantern_latch_pulse_local import LOW, SHOP, START
from tools import lantern_latch_pulse_assistant as a
from tools import lantern_latch_pulse_confirm as c
from tools import lantern_latch_pulse_continuous as live

CLIENT = {"name": "private-marker", "version": "1"}
CAPS = {"elicitation": {"form": {}}}
META = {
    a.KEY + "protocolVersion": "2026-07-28",
    a.KEY + "clientCapabilities": CAPS,
    a.KEY + "clientInfo": CLIENT,
}
YES = {"action": "accept", "content": {"review": True}}
CALL = {"name": "check_saved_price_alerts", "arguments": {}}


def request(key, method="tools/call", **params):
    return {"jsonrpc": "2.0", "id": key, "method": method, "params": params}


class Confirmation(unittest.TestCase):
    def setUp(self):
        self.t = 100
        self.reader = Mock(spec=a.Reader)
        self.reader.check.return_value = a.reply("needs_verification")

    def connect(self, modern, *, caps=CAPS, sample=False):
        self.gate = c.Gate(self.reader, "ko", sample=sample, clock=lambda: self.t)
        self.meta = (
            {"_meta": META | {a.KEY + "clientCapabilities": caps}} if modern else {}
        )
        if modern:
            result = self.send(request(1, "server/discover", **self.meta))
            self.assertIn("2026-07-28", result["supportedVersions"])
        else:
            result = self.send(
                request(
                    1,
                    "initialize",
                    protocolVersion="2025-11-25",
                    clientInfo=CLIENT,
                    capabilities=caps,
                )
            )
            self.assertEqual(result["protocolVersion"], "2025-11-25")
            notice = {"jsonrpc": "2.0", "method": "notifications/initialized"}
            self.assertEqual(self.gate.handle(notice), [])

    def send(self, message):
        [answer] = self.gate.handle(message)
        self.assertNotIn("private-marker", json.dumps(answer))
        self.assertEqual(answer["jsonrpc"], "2.0")
        self.assertEqual(
            answer["id"], message["id"] if "method" in message else self.original
        )
        return answer["result"]

    def blocked(self, message):
        result = self.send(message)
        self.assertIs(result["isError"], True)
        self.assertNotIn("structuredContent", result)
        self.assertNotIn("inputRequests", result)
        return result["content"]

    def ask(self, key=10):
        self.original = key
        message = request(key, **CALL, **self.meta)
        if self.meta:
            result = self.send(message)
            self.assertEqual(result["resultType"], "input_required")
            self.assertEqual(set(result["inputRequests"]), {"confirm"})
            self.token = result["requestState"]
            form = result["inputRequests"]["confirm"]
        else:
            [form] = self.gate.handle(message)
            self.token = form["id"]
        self.assertIsInstance(self.token, str)
        self.assertTrue(self.token)
        self.assertNotIn("private-marker", json.dumps(form))
        self.assertEqual(form["method"], "elicitation/create")
        schema = form["params"]["requestedSchema"]
        self.assertEqual(schema["required"], ["review"])
        self.assertEqual(list(schema["properties"]), ["review"])
        field = schema["properties"]["review"]
        self.assertEqual(field["type"], "boolean")
        self.assertNotIn("default", field)
        return form["params"]["message"]

    def answer(self, result=YES, key=11):
        if not self.meta:
            return {"jsonrpc": "2.0", "id": self.token, "result": result}
        return request(
            key,
            **CALL,
            **self.meta,
            requestState=self.token,
            inputResponses={"confirm": result},
        )

    def test_discovery_and_prompt_have_no_read_authority(self):
        for modern in (False, True):
            self.connect(modern)
            for key, method in enumerate(
                ("tools/list", "prompts/list", "prompts/get"), 2
            ):
                args = (
                    {"name": "review_saved_alerts"} if method == "prompts/get" else {}
                )
                self.send(request(key, method, **self.meta, **args))
            self.blocked(
                request(
                    5,
                    name=CALL["name"],
                    arguments={"sku": "private-marker"},
                    **self.meta,
                )
            )
            self.ask()
        self.reader.check.assert_not_called()

    def test_legacy_call_needs_initialized_notification(self):
        gate = c.Gate(self.reader, "ko")
        call = request(3, **CALL)
        self.assertIn("error", gate.handle(call)[0])
        gate.handle(
            request(
                4,
                "initialize",
                protocolVersion="2025-11-25",
                clientInfo=CLIENT,
                capabilities=CAPS,
            )
        )
        self.assertIn("error", gate.handle(request(5, **CALL))[0])
        self.reader.check.assert_not_called()

    def test_missing_and_url_only_capabilities(self):
        for modern in (False, True):
            for caps in ({}, {"elicitation": {"url": {}}}):
                self.connect(modern, caps=caps)
                self.blocked(request(10, **CALL, **self.meta))
        self.reader.check.assert_not_called()

    def test_only_an_explicit_boolean_grants_one_read(self):
        answers = [
            {"action": "decline"},
            {"action": "cancel"},
            {"action": "accept"},
            YES | {"extra": "private-marker"},
            {"action": "accept", "content": {"review": True, "extra": 1}},
            *(
                {"action": "accept", "content": {"review": val}}
                for val in (None, False, 1, "true", [])
            ),
        ]
        for modern in (False, True):
            for answer in answers:
                with self.subTest(modern=modern, answer=answer):
                    self.connect(modern)
                    self.ask()
                    self.blocked(self.answer(answer))
                    if modern:
                        self.blocked(self.answer(key=12))
                    else:
                        self.assertEqual(self.gate.handle(self.answer()), [])
        self.reader.check.assert_not_called()

    def test_busy_duplicate_and_second_approval(self):
        for modern in (False, True):
            self.connect(modern)
            self.ask()
            original = self.token
            self.blocked(request(20, **CALL, **self.meta))
            self.reader.check.assert_not_called()
            self.t += 29.99
            result = self.send(self.answer())
            self.assertEqual(result["structuredContent"], a.reply("needs_verification"))
            late = self.answer(key=21)
            self.ask(30)
            self.assertNotEqual(original, self.token)
            if modern:
                self.blocked(late)
            else:
                self.assertEqual(self.gate.handle(late), [])
            self.reader.check.assert_called_once_with()
            self.reader.check.reset_mock()
            # A stale response must leave the fresh, unrelated approval usable.
            self.assertIs(self.send(self.answer(key=31))["isError"], False)
            self.reader.check.assert_called_once_with()
            self.reader.check.reset_mock()

    def test_rejected_legacy_initialize_preserves_modern_session(self):
        self.connect(True)
        self.ask()
        mixed = request(
            20,
            "initialize",
            protocolVersion="2025-11-25",
            clientInfo=CLIENT,
            capabilities=CAPS,
        )
        [error] = self.gate.handle(mixed)
        self.assertEqual(error["error"]["code"], -32602)
        self.reader.check.assert_not_called()
        self.assertIs(self.send(self.answer())["isError"], False)
        self.reader.check.assert_called_once_with()

    def test_response_at_deadline_without_idle_tick(self):
        for modern in (False, True):
            self.connect(modern)
            self.ask()
            self.t += 30
            if modern:
                self.blocked(self.answer())
            else:
                self.assert_cancelled(self.gate.handle(self.answer()), timed_out=True)
        self.reader.check.assert_not_called()

    def test_timeout_cancels_only_outstanding_legacy_call(self):
        for modern in (False, True):
            self.connect(modern)
            self.ask()
            self.t += 30
            if modern:
                self.assertEqual(self.gate.expire(), [])
                self.blocked(self.answer())
            else:
                self.assert_cancelled(self.gate.expire(), timed_out=True)
                self.assertEqual(self.gate.handle(self.answer()), [])
            self.assertEqual(self.gate.expire(), [])
            self.ask(20)
        self.reader.check.assert_not_called()

    def assert_cancelled(self, messages, *, timed_out):
        [cancel] = [m for m in messages if "method" in m]
        self.assertEqual(cancel["method"], "notifications/cancelled")
        self.assertEqual(cancel["params"]["requestId"], self.token)
        self.assertEqual(len(messages), 2 if timed_out else 1)
        if timed_out:
            [error] = [m for m in messages if "result" in m]
            self.assertEqual(error["id"], self.original)
            self.assertIs(error["result"]["isError"], True)
            self.assertNotIn("structuredContent", error["result"])

    def test_legacy_cancellation_suppresses_late_accept(self):
        self.connect(False)
        self.ask()
        notice = {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": self.original},
        }
        self.assert_cancelled(self.gate.handle(notice), timed_out=False)
        self.assertEqual(self.gate.handle(self.answer()), [])
        self.reader.check.assert_not_called()

    def test_modern_retry_bound_to_client_and_state_but_not_trace(self):
        for change in (
            {a.KEY + "clientInfo": CLIENT | {"version": "2"}},
            {a.KEY + "clientCapabilities": CAPS | {"roots": {}}},
        ):
            self.connect(True)
            self.ask()
            retry = self.answer()
            retry["params"]["_meta"] = META | change
            self.blocked(retry)
        self.connect(True)
        self.ask()
        self.blocked(self.answer(key=self.original))
        replay = self.answer()
        self.connect(True)
        self.blocked(replay)
        self.reader.check.assert_not_called()
        self.ask()
        retry = self.answer()
        retry["params"]["_meta"] = META | {"progressToken": "other"}
        del retry["params"]["arguments"]
        self.assertIs(self.send(retry)["isError"], False)
        self.reader.check.assert_called_once_with()

    def test_modern_invalid_continuation_spends_its_challenge(self):
        for change in (
            {"arguments": {"review": True}},
            {"inputResponses": {}},
            {"inputResponses": {"confirm": YES, "extra": YES}},
        ):
            self.connect(True)
            self.ask()
            retry = self.answer()
            retry["params"].update(change)
            self.blocked(retry)
            self.blocked(self.answer(key=12))
        self.reader.check.assert_not_called()

    def test_challenge_consumed_before_reader_is_invoked(self):
        for modern in (False, True):
            self.connect(modern)
            self.ask()

            def read(modern=modern):
                self.reader.check.assert_called_once_with()
                replay = self.answer(key=12)
                if modern:
                    self.blocked(replay)
                else:
                    self.assertEqual(self.gate.handle(replay), [])
                return a.reply("no_match")

            self.reader.check.side_effect = read
            self.assertIs(self.send(self.answer())["isError"], False)
            self.reader.check.assert_called_once_with()
            self.reader.check.reset_mock()

    def test_failed_or_invalid_reads_are_indistinguishable_from_denial(self):
        self.connect(True)
        self.ask()
        error = self.blocked(self.answer({"action": "decline"}))
        valid = a.reply("no_match")
        self.reader.check.side_effect = [
            OSError("private-marker"),
            a.reply("unavailable"),
            a.reply("private-marker"),
            valid | {"may_display": 0},
            valid | {"sample": True},
            valid | {"sku": "private-marker"},
        ]
        for key in range(20, 32, 2):
            self.ask(key)
            self.assertEqual(self.blocked(self.answer(key=key + 1)), error)
        self.assertEqual(self.reader.check.call_count, 6)

    def test_sample_is_identified_before_approval_and_in_result(self):
        self.connect(True)
        private = self.ask()
        self.connect(True, sample=True)
        self.assertNotEqual(self.ask(), private)
        sample = a.reply("needs_verification", sample=True)
        self.reader.check.return_value = sample
        self.assertEqual(self.send(self.answer())["structuredContent"], sample)


class WatchDuringApproval(unittest.TestCase):
    quotes = fixtures.Continuous.quotes
    begin = fixtures.Continuous.begin
    capture = fixtures.Continuous.capture

    def setUp(self):
        fixtures.Continuous.setUp(self)
        self.begin()
        reader = a.Reader(self.source, self.device, SHOP)
        self.gate = c.Gate(reader, "ko", clock=lambda: (self.now - START) / 1000)

    def ask(self, key=10):
        with patch.object(a.sqlite3, "connect", side_effect=AssertionError):
            [reply] = self.gate.handle(request(key, _meta=META, **CALL))
        return request(
            key + 1,
            _meta=META,
            **CALL,
            requestState=reply["result"]["requestState"],
            inputResponses={"confirm": YES},
        )

    def resolve(self, retry, expected=None):
        before = self.source.read_bytes(), self.device.read_bytes()
        [reply] = self.gate.handle(retry)
        self.assertEqual((self.source.read_bytes(), self.device.read_bytes()), before)
        result = reply["result"]
        if expected:
            self.assertEqual(result["structuredContent"], a.reply(expected))
        else:
            self.assertIs(result["isError"], True)
            self.assertNotIn("structuredContent", result)

    def test_new_crossing_recovery_and_withdrawal_during_wait(self):
        retry = self.ask()
        self.capture(1, LOW)
        self.resolve(retry, "needs_verification")
        retry = self.ask(20)
        self.capture(2)
        self.resolve(retry, "no_match")
        self.capture(3, LOW)
        retry = self.ask(30)
        live.withdraw(self.device)
        self.resolve(retry)

    def test_sale_ends_while_valid_approval_pending(self):
        self.capture(1, LOW, ends=(5, 5))
        retry = self.ask()
        self.now = START + 5000
        self.resolve(retry, "uncertain")

    def test_freshness_expires_while_valid_approval_pending(self):
        self.capture(1, LOW)
        self.now += live.AGE_MS
        retry = self.ask()
        self.now += 1
        self.resolve(retry)
