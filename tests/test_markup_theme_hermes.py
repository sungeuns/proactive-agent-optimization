"""Exercise the synthetic Hermes bridge with no browser, network or install."""

import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from optional import markup_theme_hermes as lab


def wire(data):
    return json.dumps(data).encode() + b"\n"


class HermesTest(unittest.TestCase):
    def test_commands(self):
        page = {"mode": "hermes", "html": "가" * (lab.MAX_BYTES // 3) + "xy"}
        self.assertEqual(len(lab.parse(wire(page))), lab.MAX_BYTES)
        self.assertIsNone(lab.parse(wire({"stop": True})))
        for bad in (
            {"mode": "hermes", "html": page["html"] + "a"},
            {"mode": "text", "html": "x"},
            {"mode": "hermes", "html": "x", "url": "file:///tmp/x"},
            {"mode": "hermes", "html": ""},
            {"mode": "hermes", "html": 0},
            {"mode": "hermes", "html": "\ud800"},
            {"stop": True, "mode": "hermes"},
            {"stop": 1},
            [],
        ):
            with self.assertRaises(ValueError):
                lab.parse(wire(bad))
        for bad in (b"", b"\xff\n", b'{"stop":true}', b'{"stop":true,"stop":true}\n'):
            with self.assertRaises(ValueError):
                lab.parse(bad)

    def test_result_withheld_on_truncation(self):
        ok = {"success": True, "output": '"금액"\n'}
        self.assertEqual(
            lab.observation(ok, 1),
            {
                "text": "금액",
                "gets": 1,
                "extractor": "browser_exec",
                "truncated": False,
            },
        )
        short = lab.observation({**ok, "output": '"unfinished', "truncated": True}, 1)
        self.assertTrue(short["truncated"])
        self.assertEqual(short["text"], "")
        for bad, count in (
            ({}, 1),
            (ok, True),
            (ok, 2),
            (ok, 0),
            ({**ok, "success": 1}, 1),
            ({**ok, "truncated": "no"}, 1),
            ({**ok, "output": "{}"}, 1),
            ({"success": True}, 1),
        ):
            with self.assertRaises(ValueError):
                lab.observation(bad, count)

    def test_protocol_uses_fresh_local_paths_only(self):
        first = "<p>단품</p><script>untrusted()</script>"
        second = "<p>배송</p>"
        lines = b"".join(wire({"mode": "hermes", "html": x}) for x in (first, second))
        stream = SimpleNamespace(buffer=io.BytesIO(lines + wire({"stop": True})))
        server = SimpleNamespace(server_port=12345)
        paths = []

        def fake(code, timeout_s):
            if code == 'print("ready")':
                return json.dumps({"success": True, "output": "ready\n"})
            self.assertNotIn("untrusted", code)
            self.assertIn("http://127.0.0.1:12345" + server.route, code)
            self.assertEqual(server.gets, 0)
            self.assertEqual(server.body, (first, second)[len(paths)].encode())
            paths.append(server.route)
            server.gets += 1
            return json.dumps({"success": True, "output": json.dumps("표시")})

        output = io.StringIO()
        with patch.object(lab.sys, "stdin", stream), redirect_stdout(output):
            lab.serve(fake, server, "test")
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(paths, ["/product/000000", "/product/000001"])
        self.assertIsNone(server.route)
        self.assertEqual(rows[0], {"ready": True, "version": "test"})
        self.assertEqual([r["text"] for r in rows[1:-1]], ["표시", "표시"])
        self.assertEqual(rows[-1], {"stopped": True, "gets": 2})
