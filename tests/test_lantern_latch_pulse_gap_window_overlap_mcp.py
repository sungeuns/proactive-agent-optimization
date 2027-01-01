"""Exercise the self-contained price resource with real stdio and no SDK."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_overlap_mcp as server

TAG = "OfferWatch-Trail-1"
URI = "offerwatch://local/prices"
TIMES = [100, 200, 300, 400, 500]
BOOK = ["BOOK", [[1, 120000], [3, 101000], [4, 99000]]]
PEN = ["PEN", [[4, 99000]]]
BODY = [TAG, "Trial", TIMES, [BOOK, PEN]]


def compact(data):
    return json.dumps(data, separators=(",", ":")).encode("ascii")


RAW = compact(BODY)


class PublicFormat(unittest.TestCase):
    def test_largest_catalog_including_extreme_values(self):
        self.assertEqual(server.parse(RAW), BODY)
        points = [[i, 999999999999 - i] for i in range(33)]
        rows = [[str(1000 + i) + "_x" * 23, points] for i in range(2000)]
        value = [TAG, "T" + "." * 47, [*range(1, 33), 9999999999], rows]
        data = compact(value)
        self.assertTrue(1024**2 < len(data) < 2 * 1024**2)
        self.assertEqual(server.parse(data), value)
        self.assertEqual(
            server.parse(compact([TAG, "a", [1, 2], [["0", [[1, 1]]]]]))[1], "a"
        )

    def test_no_coercions_or_unrecognized_fields(self):
        cases = [
            [TAG, "Trial", TIMES, [BOOK], "extra"],
            ["Trail", "Trial", TIMES, [BOOK]],
            {"series": "Trial", "cap": 100000},
            [],
        ]
        for series in (False, 1, ".", "1Shop", "A" * 49, "A\n", "A/", "Aé", ""):
            cases.append([TAG, series, TIMES, [BOOK]])
        for timestamps in (
            [1],
            [1, 2, 2, 4, 5],
            [1, 2, 4, 3, 5],
            [1, 2, 3, 4, 10**10],
            [0, 2, 3, 4, 5],
            [True, 2, 3, 4, 5],
            [1.0, 2, 3, 4, 5],
            "12345",
        ):
            cases.append([TAG, "Trial", timestamps, [BOOK]])
        cases.append([TAG, "Trial", list(range(1, 35)), [["B", [[33, 1]]]]])
        for rows in (
            [],
            [BOOK, BOOK],
            [PEN, BOOK],
            [BOOK, PEN, ["book", [[4, 5]]]],
            [["BOOK", [[4, 123]], "extra"]],
            [["A", 1]],
            [[str(1000 + i), [[4, 1]]] for i in range(2001)],
        ):
            cases.append([TAG, "Trial", TIMES, rows])
        for sku in ("-sku", "a\n", "x y", "a" * 51, "a/b", "Æ", "", None):
            cases.append([TAG, "Trial", TIMES, [[sku, [[4, 1]]]]])
        for points in (
            [],
            [[4]],
            [["4", 1]],
            [[3, 1]],
            [[4, False]],
            [[4, 10**12]],
            [[4, 0]],
            [[4, -1]],
            [[True, 2], [4, 1]],
            [[-1, 2], [4, 1]],
            [[5, 9], [4, 1]],
            [[4, 2], [4, 1]],
            [[0, 2], [4, 2]],
            [[2, 1], [4, 2]],
            [[3, 3], [2, 2], [4, 1]],
            [[4, 5, 1]],
        ):
            cases.append([TAG, "Trial", TIMES, [["A", points]]])
        for i, value in enumerate(cases):
            with self.subTest(index=i), self.assertRaises(ValueError):
                server.parse(compact(value))

    def test_packet_bytes_are_exact(self):
        valid = compact([TAG, "T", [1, 2], [["A", [[0, 9], [1, 7]]]]])
        for raw in (
            None,
            bytearray(valid),
            valid.decode(),
            b"",
            b" " + valid,
            valid + b"\n",
            valid + valid,
            b"\xef\xbb\xbf" + valid,
            b"\xff",
            b"[" * 2000 + b"]" * 2000,
            b'{"x":0,"\\u0078":1}',
            valid.replace(b'"A"', b'"\\u0041"'),
            valid.replace(b"[0,", b"[-0,"),
            valid.replace(b",9]", b",9e0]"),
            valid.replace(b",9]", b",NaN]"),
            valid + b" " * (2 * 1024**2),
        ):
            with self.assertRaises(ValueError):
                server.parse(raw)


def request(method, key, **params):
    return {"jsonrpc": "2.0", "method": method, "id": key, "params": params}


INIT = request(
    "initialize",
    0,
    protocolVersion="2025-11-25",
    capabilities={},
    clientInfo={"name": "test", "version": "1"},
)
READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}
READ = request("resources/read", "read", uri=URI)
CONTENT = {
    "contents": [{"uri": URI, "mimeType": "application/json", "text": RAW.decode()}]
}


def wire(messages):
    return b"".join(
        (x if isinstance(x, bytes) else compact(x)) + b"\n" for x in messages
    )


class LocalResource(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.packet = self.root / "public.json"
        self.packet.write_bytes(RAW)
        self.script = self.root / "merchant.py"
        self.script.write_bytes(Path(server.__file__).read_bytes())

    def invoke(self, *args, raw=b"", hold=False):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-S", self.script.name, *args],
            input=raw,
            cwd=self.root,
            capture_output=True,
            check=False,
            timeout=8,
        )
        self.assertEqual(proc.returncode, 2 if hold else 0, proc.stderr)
        self.assertEqual(proc.stderr, b"hold\n" if hold else b"")
        if hold:
            self.assertEqual(proc.stdout, b"")
        self.assertNotIn(b"PRIVATE", proc.stdout)
        self.assertNotIn(str(self.root).encode(), proc.stdout)
        return [json.loads(s) for s in proc.stdout.splitlines()]

    def call(self, *messages):
        return self.invoke(self.packet.name, raw=wire(messages))

    def test_single_resource_unchanged_bytes(self):
        frames = self.call(
            INIT,
            READY,
            request("ping", 1),
            request("resources/list", 2),
            request("resources/templates/list", 3),
            READ,
            READ,
        )
        self.assertEqual([x["id"] for x in frames], [0, 1, 2, 3, "read", "read"])
        self.assertTrue(all(x["jsonrpc"] == "2.0" for x in frames))
        init, ping, listed, templates, first, second = [x["result"] for x in frames]
        self.assertEqual(init["protocolVersion"], "2025-11-25")
        self.assertEqual(init["capabilities"], {"resources": {}})
        self.assertEqual(ping, {})
        self.assertEqual(
            listed,
            {
                "resources": [
                    {
                        "uri": URI,
                        "mimeType": "application/json",
                        "name": "Public price observations",
                    }
                ]
            },
        )
        self.assertEqual(templates, {"resourceTemplates": []})
        self.assertEqual(first, CONTENT)
        self.assertEqual(second, first)

    def test_order_and_notifications(self):
        messages = [
            READY,
            READ,
            INIT,
            READ,
            READY | {"params": {"cap": 9}},
            READ,
            request("notifications/initialized", 4),
            READ,
            READY,
            INIT,
            {"jsonrpc": "2.0", "method": "resources/read", "params": {"uri": URI}},
            READ,
        ]
        replies = self.call(*messages)
        self.assertEqual(len(replies), 8)
        for index in (0, 2, 3, 4, 5, 6):
            self.assertIn("error", replies[index])
        self.assertEqual(replies[7]["result"], CONTENT)
        bad = [
            INIT | {"params": p}
            for p in (
                None,
                [],
                {},
                INIT["params"] | {"clientInfo": {}},
                INIT["params"] | {"capabilities": []},
                INIT["params"] | {"cap": 1},
            )
        ]
        replies = self.call(*bad, READY, READ)
        self.assertEqual(len(replies), len(bad) + 1)
        self.assertTrue(all("error" in r for r in replies))

    def test_unknown_methods_and_private_parameters_do_not_work(self):
        bad = [
            request(m, 1)
            for m in (
                "tools/call",
                "tools/list",
                "resources/subscribe",
                "resources/unsubscribe",
                "prompts/list",
                "server/discover",
            )
        ]
        bad.extend(
            request("resources/read", 2, uri=uri)
            for uri in (
                "file:///PRIVATE",
                URI + "?sku=PRIVATE",
                URI + "#",
                URI + "/",
                None,
            )
        )
        for key in ("sku", "cap", "time", "cursor", "budget", "agent", "path", "_meta"):
            bad.append(
                request("resources/read", 3, uri=URI, **{key: {"id": "PRIVATE"}})
            )
        bad.extend(
            [
                request("resources/list", 4, cursor="PRIVATE"),
                request("resources/templates/list", 5, _meta={"amount": 1}),
                request("ping", 6, extra="PRIVATE"),
                request("resources/read", 7),
                READ | {"unknown": "PRIVATE"},
                READ | {"id": True},
                READ | {"id": None},
            ]
        )
        result = self.call(INIT, READY, *bad, READ)
        self.assertEqual(len(result), len(bad) + 2)
        self.assertTrue(all(set(x) == {"jsonrpc", "id", "error"} for x in result[1:-1]))
        self.assertEqual(result[1]["error"]["code"], -32601)
        self.assertEqual(result[7]["error"]["code"], -32002)
        self.assertEqual(result[-1]["result"], CONTENT)

    def test_bad_frame_recovery_and_unterminated_frames(self):
        messages = [
            b"\xff",
            b'{"method":"ping","method":"other"}',
            b"[" * 2000 + b"]" * 1999,
            b'{"a":NaN}',
            b'{"id":1e1000}',
            compact(READ).replace(b'"uri":', b'"uri":"PRIVATE","\\u0075ri":'),
        ]
        replies = self.call(INIT, READY, *messages, READ)
        self.assertEqual(
            [row["error"]["code"] for row in replies[1:-1]], [-32700] * len(messages)
        )
        self.assertEqual(replies[-1]["result"], CONTENT)
        for tail in (compact(READ), b"X" * server.LINE_LIMIT + b"\n" + wire([READ])):
            out = self.invoke(self.packet.name, raw=wire([INIT, READY]) + tail)
            self.assertEqual(len(out), 2)
            self.assertEqual(out[-1]["error"]["code"], -32700)

    def test_invalid_or_special_files_never_open_session(self):
        other = self.root / "PRIVATE"
        other.symlink_to(self.packet)
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        for args in (
            (),
            ("missing",),
            (self.root,),
            (self.packet, "PRIVATE"),
            (other,),
            (fifo,),
        ):
            self.invoke(*args, raw=wire([INIT, READY, READ]), hold=True)
        for body in (
            b"",
            RAW + b"\n",
            b'{"budget":"PRIVATE"}',
            RAW + b" " * (2 * 1024**2),
        ):
            self.packet.write_bytes(body)
            self.invoke(self.packet, raw=wire([INIT, READY, READ]), hold=True)

    def test_replacement_does_not_change_a_running_session(self):
        session = server.Session(self.packet)
        new = self.root / "new"
        replacement = RAW.replace(b"Trial", b"Other")
        new.write_bytes(replacement)
        new.replace(self.packet)
        out = io.BytesIO()
        server.serve(session, io.BytesIO(wire([INIT, READY, READ])), out)
        self.assertEqual(json.loads(out.getvalue().splitlines()[-1])["result"], CONTENT)
        self.assertEqual(
            self.call(INIT, READY, READ)[1]["result"]["contents"][0]["text"],
            replacement.decode(),
        )
