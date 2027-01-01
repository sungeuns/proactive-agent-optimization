"""Check the one-scope public resource without an SDK, network or private ledger."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from tools import offerwatch_renew_sentry_mcp as mcp

wire = mcp.origin
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
FIRST = "PocketLab,CL-101,04524,1,99700,120000,4000,1,118000"
LAST = "PocketLab,CL-101,04524,3,99900,96000,4000,1,118000"
HOLD = "PocketLab,CL-101,04524,4,99901,96000,4000,0,118000"
EXPECTED = {
    "scope": ["PocketLab", "CL-101", "04524"],
    "price": [3, 99900, 96000, 4000, True, 118000],
}
URI = "offerwatch://local/delivered-price"


def request(session, method="resources/read", *, modern=False, key=1, **params):
    if modern:
        params["_meta"] = {wire.PROTOCOL: wire.CURRENT, wire.CAPS: {}}
    return session.handle(
        {"jsonrpc": "2.0", "method": method, "id": key, "params": params}
    )


class PublicOnly(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory).resolve() / "public.csv"
        self.publish(FIRST, LAST)
        self.session = mcp.Session(self.path)
        response = request(
            self.session,
            "initialize",
            protocolVersion=wire.LEGACY,
            capabilities={},
            clientInfo={"name": "LocalReader", "version": "1"},
        )
        self.assertEqual(
            response["result"]["capabilities"], {"resources": {"subscribe": True}}
        )
        self.session.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def publish(self, *lines):
        tmp = self.path.with_suffix(".next")
        tmp.write_text("\n".join((HEADER, *lines, "")), encoding="ascii")
        tmp.replace(self.path)

    def subscribe(self):
        self.assertEqual(
            request(self.session, "resources/subscribe", uri=URI)["result"], {}
        )

    def updated_once(self):
        self.assertEqual(
            self.session.updates(),
            [
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/resources/updated",
                    "params": {"uri": URI},
                }
            ],
        )
        self.assertEqual(self.session.updates(), [])

    def read(self):
        return request(self.session, uri=URI)

    def test_historical_snapshot_returns_only_last_row_no_actions(self):
        result = self.read()["result"]["contents"]
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["uri"], URI)
        self.assertEqual(result[0]["mimeType"], "application/json")
        self.assertEqual(json.loads(result[0]["text"]), EXPECTED)
        self.assertNotIn("120000", result[0]["text"])
        for uri in (wire.URI, "file:///other", "", URI + "?sku=other"):
            with self.subTest(uri=uri):
                self.assertIn("error", request(self.session, uri=uri))
        for method in ("tools/call", "tools/list", "resources/write"):
            self.assertEqual(request(self.session, method)["error"]["code"], -32601)
        self.assertIn("error", request(self.session, uri=URI, budget=100000))
        self.assertEqual(
            request(self.session, "resources/list", modern=True)["result"]["resources"],
            [mcp.RESOURCE],
        )

    def test_single_replacement_no_prefix_and_intervening_read(self):
        self.subscribe()
        self.publish(LAST)
        self.assertEqual(self.session.updates(), [])
        self.publish(HOLD)
        contents = self.read()["result"]["contents"]
        self.assertEqual(
            json.loads(contents[0]["text"])["price"],
            [4, 99901, 96000, 4000, False, 118000],
        )
        self.updated_once()
        request(self.session, "resources/unsubscribe", uri=URI)
        self.publish(LAST)
        self.assertEqual(self.session.updates(), [])
        self.assertIn("error", self.read())

    def test_error_and_recovery_without_revision_change(self):
        self.subscribe()
        for lines in (
            (),
            (FIRST,),
            (LAST.replace("96000", "96001"),),
            (LAST.replace("04524", "63122"),),
            (HOLD.replace("99901", "99900"),),
            (HOLD.replace(",4,", ",5,"),),
            (LAST.replace("4000", "5000"), HOLD),
            (FIRST.replace("120000", "unknown"), HOLD),
            (LAST, HOLD.replace("CL-101", "CL-102")),
        ):
            with self.subTest(lines=lines):
                self.publish(*lines)
                self.updated_once()
                failure = self.read()
                self.assertEqual(failure["error"]["code"], -32603)
                self.assertNotIn(str(self.path), json.dumps(failure))
                self.assertEqual(self.session.updates(), [])
                self.publish(LAST)
                self.updated_once()
                self.assertIn("result", self.read())

    def test_deleted_then_identical_restore_across_direct_reads(self):
        self.subscribe()
        self.path.unlink()
        self.assertIn("error", self.read())
        self.updated_once()
        self.publish(FIRST, LAST)
        self.assertIn("result", self.read())
        self.updated_once()

    def test_new_listener_does_not_consume_others_updates(self):
        listen = {"notifications": {"resourceSubscriptions": [URI]}}

        def subscribe(key):
            ack = request(
                self.session, "subscriptions/listen", modern=True, key=key, **listen
            )
            self.assertEqual(ack["params"], {**listen, "_meta": {wire.SUB_ID: key}})

        subscribe("a")
        self.publish(HOLD)
        subscribe("b")
        self.assertEqual(
            self.session.updates(),
            [wire.notice("notifications/resources/updated", "a", uri=URI)],
        )
        self.path.write_text("damaged", encoding="ascii")
        events = self.session.updates()
        self.assertEqual(
            [e["params"]["_meta"][wire.SUB_ID] for e in events], ["a", "b"]
        )
        self.session.handle(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": "a"},
            }
        )
        self.publish(HOLD)
        self.assertEqual(
            self.session.updates(),
            [wire.notice("notifications/resources/updated", "b", uri=URI)],
        )

    def test_wrong_source_paths_non_csv_and_links(self):
        link = self.path.with_name("alias.csv")
        link.symlink_to(self.path)
        for source in (
            "relative.csv",
            self.path.parent,
            link,
            self.path.parent / ".." / "none",
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                mcp.Session(source)
        link.unlink()
        os.link(self.path, link)
        with self.assertRaises(ValueError):
            mcp.Session(self.path)
        for raw in (b"{}", b"\xff", b"", json.dumps(EXPECTED).encode()):
            self.publish(LAST)
            self.path.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                mcp.Session(self.path)

    def test_refuse_extra_arguments_and_hide_local_paths(self):
        for args in (
            [],
            ["relative.csv"],
            [self.path, self.path],
            [self.path.with_name("missing.csv")],
        ):
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(mcp.main(args), 2)
            self.assertEqual(err.getvalue(), "hold\n")
