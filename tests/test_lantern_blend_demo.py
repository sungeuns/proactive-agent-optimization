"""A browser export is a local test case and can never authorize shop access."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import lantern_blend_demo as app

BASE = {
    "type": "offerwatch.blend.demo/1",
    "order": list(range(70, 50, -1)),
    "budget": 297700,
    "event": "first",
    "before": {"count": 20, "limit": 2},
    "after": {"count": 20, "limit": 0},
}


def payload(**changes):
    return json.dumps(BASE | changes).encode()


class Demo(unittest.TestCase):
    def test_isolated(self):
        cmd = [sys.executable, "-I", "-B", str(ROOT / "tools/lantern_blend_demo.py")]
        data = json.loads(subprocess.check_output(cmd, input=payload()))
        self.assertTrue(data["simulation"])
        self.assertEqual(
            [data[k] for k in ("networkRequests", "deliveries", "orders")], [0, 0, 0]
        )
        results = data["results"]
        self.assertEqual(results["html"], results["json"])
        self.assertEqual(
            results["html"],
            {
                "status": "ready",
                "basket": {
                    "sku": "TEA-51×2 + TEA-52×1",
                    "krw": 297700,
                    "without": 312700,
                },
                "carts": 1,
                "reads": 4,
                "repeat": "spent",
            },
        )
        self.assertEqual(
            results["scope"],
            {
                "status": "unchanged",
                "basket": None,
                "carts": 0,
                "reads": 3,
                "repeat": "closed",
            },
        )
        for extra, raw in [
            (["custom.json"], payload()),
            ([], payload(host="example.invalid")),
            ([], b" " * 2049),
        ]:
            result = subprocess.run(
                cmd + extra, input=raw, capture_output=True, check=False
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"example.invalid", result.stderr)

    def test_reorder_filter_and_expansion(self):
        with patch("socket.socket", side_effect=AssertionError):
            data = app.replay(payload(event="better", budget=302700))["results"]
            self.assertEqual(data["json"]["basket"]["sku"], "TEA-64×1 + TEA-70×2")
            data = app.replay(
                payload(
                    before={"count": 1, "limit": 2},
                    after={"count": 20, "limit": 2},
                    budget=302700,
                )
            )["results"]
            self.assertEqual(data["scope"]["status"], "over_budget")
            self.assertEqual(data["html"]["basket"]["krw"], 302700)
            data = app.replay(payload(order=[70, 52, 51], budget=297800))["results"]
            self.assertEqual(data["json"]["basket"]["sku"], "TEA-51×1 + TEA-52×2")
            data = app.replay(payload(order=[70, 52], budget=297800))["results"]
            self.assertEqual(data["json"]["status"], "unchanged")

    def test_untrusted_fields(self):
        for raw in [
            b"",
            b"[]",
            b"null",
            b"\xff",
            b"0" * 2049,
            b"{}{}",
            payload() + b"{}",
            payload().replace(b'"limit": 2', b'"limit": 0,"limit": 2'),
            payload().replace(b'"budget":', b'"budget": 8, "budget":'),
            payload(approved=True),
            payload(merchant="local"),
            payload(event="targets"),
            payload(type="demo"),
            payload(order=[51, 51]),
            payload(order=[51]),
            payload(order=[51, 71]),
            payload(order=[[51], 52]),
            payload(order=[51, 52.0]),
            payload(after={"count": 0, "limit": 2}),
            payload(before={"count": 20, "limit": False}),
            payload(after={"count": 20, "limit": 0, "send": True}),
            payload(budget=True),
            payload(budget=0),
            payload(budget=float("inf")),
            payload(budget=10**9),
        ]:
            with self.subTest(raw=raw[:50]), self.assertRaises(ValueError):
                app.parse(raw)


if __name__ == "__main__":
    unittest.main()
