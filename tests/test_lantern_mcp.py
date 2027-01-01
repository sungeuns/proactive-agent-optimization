"""Check the self-contained stdio fixture without an SDK or a network."""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "examples/lantern/merchant.py"
spec = importlib.util.spec_from_file_location("local_merchant", SCRIPT)
merchant = importlib.util.module_from_spec(spec)
spec.loader.exec_module(merchant)
TOKEN = "a" * 32


def messages(requests):
    encoded = "".join(
        json.dumps({"jsonrpc": "2.0", **r}) + "\n" if isinstance(r, dict) else r + "\n"
        for r in requests
    )
    res = subprocess.check_output(
        [sys.executable, "-B", "-I", str(SCRIPT), "--sample"],
        input=encoded,
        text=True,
        timeout=8,
    )
    return [json.loads(row) for row in res.splitlines()]


def call(args):
    return {"name": merchant.NAME, "arguments": args}


class Merchant(unittest.TestCase):
    def test_no_customer_parameters(self):
        seen = set()

        def reject(_token):
            self.fail("Unexpected fetch")

        for args in (
            {"check": TOKEN, "sku": "6"},
            {"check": TOKEN, "budget": 99000},
            {"check": "A" * 32},
            {"check": True},
            {},
            None,
        ):
            self.assertTrue(merchant.call(call(args), reject, seen)["isError"])
        self.assertEqual(seen, set())

    def test_server_data(self):
        for patch in (
            {"label": "OTHER"},
            {"check": "b" * 32},
            {"expires": 1},
            {"last": 1},
            {"email": "example.invalid"},
            {"until": 9999999999},
        ):
            result = merchant.call(
                call({"check": TOKEN}),
                lambda t, patch=patch: merchant.sample(t) | patch,
                set(),
            )
            self.assertTrue(result["isError"])
            self.assertNotIn("structuredContent", result)
        result = merchant.call(call({"check": TOKEN}), lambda t: None, set())
        self.assertTrue(result["isError"])

    def test_sequence(self):
        request = {"id": 5, "method": "tools/call", "params": call({"check": TOKEN})}
        out = messages(
            [
                request,
                {
                    "id": 2,
                    "method": "initialize",
                    "params": {"protocolVersion": merchant.VERSION},
                },
                request,
                {"method": "notifications/initialized"},
                {"id": 4, "method": "tools/list"},
                request,
                request,
                {"id": 8, "method": "create_order"},
            ]
        )
        self.assertEqual(len(out), 7)
        for index in (0, 2, 6):
            self.assertIn("error", out[index])
        self.assertEqual(out[1]["result"]["protocolVersion"], merchant.VERSION)
        self.assertEqual(out[3]["result"]["tools"], [merchant.TOOL])
        r = out[4]["result"]
        self.assertEqual(json.loads(r["content"][0]["text"]), r["structuredContent"])
        self.assertEqual(r["structuredContent"]["check"], TOKEN)
        self.assertTrue(out[5]["result"]["isError"])

    def test_invalid_input(self):
        for bad in ('{"id":1,"id":2}', "[" * 35, "x" * 16385):
            self.assertEqual(messages([bad]), [])


if __name__ == "__main__":
    unittest.main()
