"""Local stdio only. No model, network, SDK, external configuration or store."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_catch_finish_mcp as m
from tools import offerwatch_catch_pages as pages

ROOT = Path(__file__).resolve().parents[1]
CLIENT = {
    "protocolVersion": "2025-11-25",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"},
}
FIRST = pages.publish("Store", [[100, {"BOOK": 120000, "PEN": 100}]]) + b"\n"
NEXT = (
    pages.publish(
        "Store",
        [[100, {"BOOK": 120000, "PEN": 100}], [101, {"BOOK": 98000, "PEN": 100}]],
    )
    + b"\n"
)
RAW = FIRST + NEXT


def packet(method, params=None):
    return {
        "jsonrpc": "2.0",
        "id": 7,
        "method": method,
        "params": {} if params is None else params,
    }


def start():
    return [
        packet("initialize", CLIENT),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]


class PublicJournal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve() / "prices.jsonl"
        self.path.write_bytes(FIRST)
        self.s = m.Session("Store", self.path)
        for msg in start():
            self.s.handle(msg)

    def request(self, uri=m.LATEST, **extra):
        return self.s.handle(packet("resources/read", {"uri": uri, **extra}))

    def get(self, uri=m.LATEST):
        contents = self.request(uri)["result"]["contents"]
        self.assertEqual(len(contents), 1)
        return contents[0]["text"]

    def test_card_and_exact_raw(self):
        expected = {
            "series": "Store",
            "end": 100,
            "lines": 1,
            "bytes": len(FIRST),
            "sha256": m.follow.stamp(FIRST),
        }
        card = self.get()
        text = self.get(m.JOURNAL)
        self.assertEqual(text.encode(), FIRST)
        self.assertEqual(m.validate(card, text, "Store"), expected)
        self.assertEqual(m.encode(expected), card.encode())
        for key, value in (
            ("series", "Other"),
            ("end", 101),
            ("bytes", False),
            ("lines", True),
            ("sha256", "0" * 64),
            ("new", {}),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                m.validate(m.encode(expected | {key: value}).decode(), text, "Store")
        for metadata, body, label in (
            (card + " ", text, "Store"),
            (card, text + "\n", "Store"),
            (card, text, "Other"),
            (card, RAW.decode(), "Store"),
        ):
            with self.assertRaises(ValueError):
                m.validate(metadata, body, label)

    def test_append_race_and_recovery(self):
        self.get()
        replacement = self.path.with_name("replacement")
        replacement.write_bytes(RAW)
        replacement.replace(self.path)
        for _ in range(2):
            self.assertEqual(self.request(m.JOURNAL)["error"]["code"], -32001)
        self.path.write_bytes(FIRST)
        self.assertEqual(self.request()["error"]["code"], -32001)
        self.path.write_bytes(RAW)
        card = self.get()
        self.assertEqual(m.validate(card, self.get(m.JOURNAL), "Store")["end"], 101)
        for raw in (
            FIRST,
            RAW.replace(b"Store", b"Other"),
            RAW.replace(b'["PEN",100]', b'["PEN",101]'),
            b"",
            RAW + b"bad\n",
        ):
            self.path.write_bytes(raw)
            for uri in (m.LATEST, m.JOURNAL):
                self.assertEqual(self.request(uri)["error"]["code"], -32001)
        self.path.write_bytes(RAW)
        self.assertEqual(self.get(), card)
        self.assertEqual(self.get(m.JOURNAL), RAW.decode())

    def test_unchanged_and_removed_prices(self):
        self.path.write_bytes(
            RAW
            + pages.publish("Store", [[101, {"BOOK": 98000, "PEN": 100}], [102, {}]])
            + b"\n"
            + pages.publish("Store", [[102, {}], [103, {}]])
            + b"\n"
        )
        card = self.get()
        self.assertEqual(m.validate(card, self.get(m.JOURNAL), "Store")["lines"], 4)

    def test_bad_journals_and_series(self):
        for raw in (
            b"",
            b"\n",
            RAW[:-1],
            RAW.replace(b"\n", b"\r\n"),
            b" " + FIRST,
            FIRST + b"\n",
            FIRST + FIRST,
            NEXT,
            RAW.replace(b"100,101", b"99,101"),
            RAW.replace(b"100,101", b"100,100"),
            RAW.replace(b"98000", b"true"),
            RAW.replace(b"98000", b"120000"),
            RAW.replace(b"98000", b"0"),
            RAW.replace(b"BOOK", b"book"),
            RAW.replace(b"Store", b"Other"),
            RAW.replace(b"PEN", b"BOOK"),
            RAW.replace(b"98000", b"98e3"),
            RAW + b"[]\n",
            b"x" * (m.LIMIT + 1) + b"\n",
            b"\xff\n",
        ):
            with self.subTest(prefix=raw[:90]), self.assertRaises(ValueError):
                m.metadata(raw, "Store")
        for bad in ("", "Store\n", " Store", "9Store", "A" * 49, False, [], None):
            with self.assertRaises(ValueError):
                m.Session(bad, self.path)

    def test_row_limit(self):
        body = FIRST + b"".join(
            pages.envelope("Store", n, n + 1, []) + b"\n" for n in range(100, 267)
        )
        self.assertEqual(m.metadata(body, "Store")["lines"], 168)
        with self.assertRaises(ValueError):
            m.metadata(body + pages.envelope("Store", 267, 268, []) + b"\n", "Store")

    def test_no_special_files(self):
        peer = self.path.with_name("peer")
        peer.write_bytes(FIRST)
        self.path.unlink()
        self.assertEqual(self.request()["error"]["code"], -32001)
        self.path.symlink_to(peer)
        self.assertEqual(self.request()["error"]["code"], -32001)
        with self.assertRaises(ValueError):
            m.Session("Store", self.path)
        self.path.unlink()
        os.mkfifo(self.path)
        self.assertEqual(self.request()["error"]["code"], -32001)
        self.path.unlink()
        with self.path.open("wb") as output:
            output.truncate(m.follow.MAX_FILE + 1)
        self.assertEqual(self.request()["error"]["code"], -32001)

    def test_request_shape_and_no_private_filters(self):
        for extra in (
            {"sku": "BOOK"},
            {"cap": 100000},
            {"_meta": {"sku": "BOOK"}},
            {"series": "Store"},
            {"path": str(self.path)},
        ):
            response = self.request(**extra)
            self.assertEqual(response["error"]["code"], -32602)
            self.assertNotIn("BOOK", str(response))
            self.assertNotIn(str(self.path), str(response))
        for uri in (
            "file:///elsewhere",
            m.JOURNAL + "?sku=BOOK",
            m.LATEST + "/",
            "offerwatch://local/order",
        ):
            self.assertEqual(self.request(uri)["error"]["code"], -32002)
        for method in (
            "tools/call",
            "tools/list",
            "resources/subscribe",
            "prompts/get",
        ):
            self.assertEqual(self.s.handle(packet(method))["error"]["code"], -32601)
        self.assertEqual(
            self.s.handle(packet("resources/list", {"cursor": "1"}))["error"]["code"],
            -32602,
        )
        self.assertEqual(
            self.s.handle(packet("resources/templates/list"))["result"],
            {"resourceTemplates": []},
        )
        self.assertEqual(self.s.handle(packet("ping"))["result"], {})
        self.assertEqual(self.path.read_bytes(), FIRST)

    def test_negotiation_and_notifications(self):
        s = m.Session("Store", self.path)
        meta = packet("resources/list")
        self.assertEqual(s.handle(meta)["error"]["code"], -32002)
        self.assertIsNone(s.handle(start()[1]))
        self.assertEqual(
            s.handle(packet("initialize", CLIENT | {"capabilities": []}))["error"][
                "code"
            ],
            -32602,
        )
        init = s.handle(start()[0])["result"]
        self.assertEqual(init["capabilities"], {"resources": {}})
        self.assertEqual(init["protocolVersion"], m.VERSION)
        self.assertEqual(s.handle(meta)["error"]["code"], -32002)
        self.assertIsNone(s.handle(start()[1]))
        names = s.handle(meta)["result"]["resources"]
        self.assertEqual([r["uri"] for r in names], [m.LATEST, m.JOURNAL])
        self.assertEqual(s.handle(start()[0])["error"]["code"], -32602)
        for bad in ([], {}, meta | {"id": True}, meta | {"jsonrpc": "1.0"}):
            self.assertEqual(s.handle(bad)["error"]["code"], -32600)

    def test_framing_and_terminal_errors(self):
        for raw in (
            b'{"id":1,"id":2}\n',
            b'{"id":1.0}\n',
            b"NaN\n",
            b"{" * 1500 + b"\n",
            b"\xff\n",
            b"{}",
        ):
            out = io.BytesIO()
            m.serve(self.s, io.BytesIO(raw), out)
            self.assertEqual(json.loads(out.getvalue())["error"]["code"], -32700)
        out = io.BytesIO()
        m.serve(
            self.s,
            io.BytesIO(b"x" * m.LINE_LIMIT + b"\n" + m.encode(packet("ping")) + b"\n"),
            out,
        )
        self.assertEqual(json.loads(out.getvalue())["error"]["code"], -32700)

    def test_real_stdio_and_quiet_startup_failure(self):
        data = b"".join(
            m.encode(item) + b"\n"
            for item in [*start(), packet("resources/read", {"uri": m.JOURNAL})]
        )

        def run(*args):
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tools.offerwatch_catch_finish_mcp",
                    *args,
                ],
                cwd=ROOT,
                env={},
                input=data,
                capture_output=True,
                check=False,
                timeout=5,
            )

        for args in (("Store", self.path), ("mcp", "Store", self.path)):
            result = run(*args)
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            init, reply = map(json.loads, result.stdout.splitlines())
            self.assertEqual(init["result"]["capabilities"], {"resources": {}})
            self.assertEqual(reply["result"]["contents"][0]["text"].encode(), FIRST)
        for args in (
            (),
            ("Store", self.path.parent),
            ("Other", self.path),
            ("Store", self.path, "extra"),
        ):
            result = run(*args)
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (2, b"", b"hold\n")
            )

    def test_finish_bundle_runs_the_public_guide_packet(self):
        from optional.catch_kit import finish_app

        guide = (ROOT / "pilot/catch-finish-mcp.ko.md").read_bytes()
        prices = guide.split(b"<<'JOURNAL'\n", 1)[1].split(b"JOURNAL\n", 1)[0]
        requests = guide.split(b"<<'MCP'\n", 1)[1].split(b"MCP\n", 1)[0]
        self.path.write_bytes(prices)
        app = self.path.with_name("OfferWatch-Finish.pyz")
        app.write_bytes(finish_app())
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                app.name,
                "mcp",
                "Store",
                self.path.name,
            ],
            cwd=app.parent,
            env={},
            input=requests,
            capture_output=True,
            timeout=5,
            check=True,
        )
        self.assertEqual(result.stderr, b"")
        responses = [json.loads(row) for row in result.stdout.splitlines()]
        self.assertEqual([r["id"] for r in responses], [1, 2, 3, 4])
        self.assertEqual(responses[1]["result"]["resources"], list(m.RESOURCES))
        card, journal = [r["result"]["contents"][0]["text"] for r in responses[2:]]
        self.assertEqual(journal.encode("ascii"), prices)
        self.assertEqual(m.validate(card, journal, "Store")["end"], 101)
        self.assertEqual(self.path.read_bytes(), prices)
