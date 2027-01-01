"""Force price changes on both sides of a subscription without sleeps or an SDK."""

import json
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_checkpoint as guard
from tools import offerwatch_renew_lookup as lookup
from tools import offerwatch_renew_lookup_mcp as public

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/renew-calendar/shift.csv"
URI = public.URI
MCP = public.protocol
FILTER = {"resourceSubscriptions": [URI]}


class SubscribeWindow(unittest.TestCase):
    def setUp(self):
        self.rows = EXAMPLE.read_bytes().splitlines(keepends=True)

    def publish(self, lines):
        stage = self.csv.with_suffix(".next")
        stage.write_bytes(b"".join(self.rows[:lines]))
        stage.replace(self.csv)

    def request(self, key, method, **params):
        if self.version == MCP.CURRENT:
            params["_meta"] = {MCP.PROTOCOL: self.version, MCP.CAPS: {}}
        request = {"jsonrpc": "2.0", "method": method, "id": key, "params": params}
        reply = self.session.handle(request)
        self.assertNotIn("error", reply)
        return reply

    def connect(self):
        self.session = self.server.Session(*self.args)
        if self.version == MCP.LEGACY:
            reply = self.request(
                1,
                "initialize",
                protocolVersion=self.version,
                capabilities={},
                clientInfo={"name": "window", "version": "1"},
            )
            self.session.handle(
                {"jsonrpc": "2.0", "method": "notifications/initialized"}
            )
        else:
            reply = self.request(1, "server/discover")
        self.assertTrue(reply["result"]["capabilities"]["resources"]["subscribe"])

    def subscribe(self):
        if self.version == MCP.LEGACY:
            reply = self.request(3, "resources/subscribe", uri=URI)
            self.assertEqual(reply["result"], {})
            return
        reply = self.request(3, "subscriptions/listen", notifications=FILTER)
        self.assertEqual(reply["method"], "notifications/subscriptions/acknowledged")
        self.assertEqual(reply["params"]["notifications"], FILTER)
        self.assertEqual(reply["params"]["_meta"][MCP.SUB_ID], 3)

    def check_read(self, key, end, expected):
        reply = self.request(key, "resources/read", uri=URI)
        (content,) = reply["result"]["contents"]
        self.assertEqual(content["uri"], URI)
        packet = content["text"].encode("ascii")
        _, observed, rows = json.loads(packet)
        self.assertEqual(observed, end)
        prices = {row[0]: row[2] for row in rows}
        self.assertEqual((prices["BAG"], prices["BOX"]), (95000, 95000))
        result = lookup.from_packet(
            packet, since=1767225600100, slots=2, watched=["BAG", "BOX"]
        )
        self.assertEqual(result["check"], expected)

    def check_updates(self, changed):
        params = {"uri": URI}
        if self.version == MCP.CURRENT:
            params["_meta"] = {MCP.SUB_ID: 3}
        event = {
            "jsonrpc": "2.0",
            "method": "notifications/resources/updated",
            "params": params,
        }
        self.assertEqual(self.session.updates(), [event] if changed else [])
        self.assertEqual(self.session.updates(), [])

    def exercise(self, scenario):
        for self.server in (public, guard):
            for self.version in (MCP.LEGACY, MCP.CURRENT):
                with (
                    self.subTest(server=self.server.__name__, version=self.version),
                    tempfile.TemporaryDirectory() as home,
                ):
                    root = Path(home).resolve()
                    self.csv = root / "public.csv"
                    self.publish(17)
                    self.args = (self.csv,)
                    if self.server is guard:
                        self.args += (root / "state.sqlite", "Sample")
                        guard.initialize(*self.args)
                    self.connect()
                    self.check_read(2, 1767657600100, [])
                    scenario()

    def test_change_before_subscription_is_only_visible_on_read(self):
        def scenario():
            self.publish(33)
            self.subscribe()
            self.check_updates(False)
            self.check_read(4, 1768089600100, ["BAG", "BOX"])
            self.check_updates(False)

        self.exercise(scenario)

    def test_change_after_subscription_survives_a_read(self):
        def scenario():
            self.subscribe()
            self.publish(33)
            self.check_read(4, 1768089600100, ["BAG", "BOX"])
            self.check_updates(True)

        self.exercise(scenario)

    def test_new_subscription_does_not_replay_the_disconnected_interval(self):
        def scenario():
            self.subscribe()
            self.session = None
            self.publish(25)
            self.connect()
            self.subscribe()
            self.check_updates(False)
            self.check_read(4, 1767916800100, ["BAG"])
            self.publish(33)
            self.check_updates(True)
            self.check_read(5, 1768089600100, ["BAG", "BOX"])

        self.exercise(scenario)
