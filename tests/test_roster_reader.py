"""Independent Python fixture and subprocess tests. Runs from an unpacked kit."""

import importlib.util
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "roster_reader", ROOT / "tools" / "roster_reader.py"
)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)

NOW = 1800000000
HOLD = {"state": "hold"}


def sample(action="choose", now=NOW):
    origin = "https://shop.example"
    check = "f" * 32
    label = "DEMO-KR"
    rows = [[30, "A1", "/p/one/", 100000, 7000], [22, "A2", "/p/two", 107000, 0]]
    items = [
        {
            "origin": origin,
            "id": i,
            "sku": sku,
            "url": origin + path,
            "root": origin + "/wp-json/",
        }
        for i, sku, path, _, _ in rows
    ]
    grant = {
        "items": items,
        "authorized": True,
        "check": check,
        "label": label,
        "end": now + 50,
        "budget": 97000,
        "after": 1,
        "discount": 10000,
    }
    roster = {
        "profile": "KR-gla-single-1",
        "origin": origin,
        "label": label,
        "amount": 10000,
        "check": check,
        "seq": 2,
        "read": now,
        "until": now + 60,
        "rows": rows,
        "eligible": [30, 22],
    }
    msg = {"action": action, "grant": grant, "roster": roster}
    if action == "confirm":
        cart = {
            "status": "ready",
            "sku": "A2",
            "currency": "KRW",
            "count": 1,
            "coupon_applied": True,
            "discount": 10000,
            "shipping": 0,
            "tax": 0,
            "decimals": 0,
            "total": 97000,
        }
        msg["receipt"] = {
            "id": 22,
            "seq": 2,
            "checked": now,
            "label": label,
            "check": check,
            "cart": cart,
        }
    return msg


class Reader(unittest.TestCase):
    def run_case(self, doc, t=NOW):
        return r.run(json.dumps(doc), t)

    def test_order_fee_tie_and_budget(self):
        x = sample()
        self.assertEqual(
            self.run_case(x), {"state": "verify", "id": 22, "minimum": 97000}
        )
        x["roster"]["eligible"] = [30]
        self.assertEqual(self.run_case(x)["id"], 30)
        x["grant"]["budget"] -= 1
        self.assertEqual(self.run_case(x), {"state": "outside"})
        x["roster"]["eligible"] = []
        self.assertEqual(self.run_case(x), {"state": "outside"})
        x["roster"]["rows"].pop()
        self.assertEqual(self.run_case(x), HOLD)

    def test_half_open_boundaries(self):
        x = sample("confirm")
        self.assertEqual(
            self.run_case(x, NOW + 4),
            {
                "state": "matched",
                "sku": "A2",
                "total": 97000,
                "id": 22,
                "seq": 2,
                "until": NOW + 5,
            },
        )
        for delta in (-1, 5, 50, 60):
            self.assertEqual(self.run_case(x, NOW + delta), HOLD)
        x["roster"]["until"] = NOW + 3
        x["grant"]["end"] = NOW + 2
        self.assertEqual(self.run_case(x)["until"], NOW + 2)
        self.assertEqual(self.run_case(x, NOW + 2), HOLD)
        x["grant"]["end"] = NOW + 30
        self.assertEqual(self.run_case(x, NOW + 3), HOLD)

    def test_approval_challenge_and_freshness(self):
        for section, changes in [
            (
                "grant",
                {
                    "authorized": 1,
                    "end": NOW,
                    "after": 2,
                    "check": "A" * 32,
                    "label": "other",
                    "discount": 5000,
                    "budget": False,
                },
            ),
            (
                "roster",
                {
                    "origin": "https://other.invalid",
                    "profile": "unknown",
                    "label": "OTHER",
                    "seq": True,
                    "amount": True,
                    "check": "e" * 32,
                    "read": NOW + 1,
                    "until": NOW + 61,
                    "eligible": [30, 30],
                    "extra": 1,
                },
            ),
            (
                "receipt",
                {
                    "check": "a" * 32,
                    "label": "OTHER",
                    "id": 30,
                    "checked": NOW + 1,
                    "seq": 1,
                    "user": "forbidden",
                },
            ),
            (
                "cart",
                {
                    "status": "declined",
                    "count": True,
                    "shipping": False,
                    "decimals": False,
                    "coupon_applied": 1,
                    "sku": "A1",
                    "tax": 1,
                    "currency": "USD",
                    "total": 96999,
                    "discount": 9000,
                },
            ),
        ]:
            for key, value in changes.items():
                with self.subTest(section=section, key=key):
                    x = sample("confirm")
                    obj = x["receipt"]["cart"] if section == "cart" else x[section]
                    obj[key] = value
                    self.assertEqual(self.run_case(x), HOLD)

    def test_unsupported_paths_and_duplicates(self):
        for path in ("/p/../a", "/p/%2f", "/p/one/", "/a?q=b", "//example/a", "/a#b"):
            x = sample()
            x["grant"]["items"][1]["url"] = x["roster"]["origin"] + path
            x["roster"]["rows"][1][2] = path
            self.assertEqual(self.run_case(x), HOLD)
        for field, value, index in [("id", 30, 0), ("sku", "a1", 1)]:
            x = sample()
            x["grant"]["items"][1][field] = value
            x["roster"]["rows"][1][index] = value
            x["roster"]["eligible"] = [30]
            self.assertEqual(self.run_case(x), HOLD)

    def test_complete_group_size(self):
        x = sample()
        for i in range(2, 101):
            card = x["grant"]["items"][0]
            path = f"/p/product{i}"
            sku = f"B{i}"
            x["grant"]["items"].append(
                dict(card, id=i + 100, sku=sku, url=card["origin"] + path)
            )
            x["roster"]["rows"].append([i + 100, sku, path, 120000, 0])
            if i == 99:
                self.assertEqual(self.run_case(x)["state"], "verify")
        self.assertEqual(self.run_case(x), HOLD)

    def test_json_line_restrictions(self):
        doc = json.dumps(sample())
        for bad in (
            doc + doc,
            doc + "\n\n",
            b"\xff",
            b" " * r.LIMIT + doc.encode(),
            doc.replace('"after": 1', '"after": 1, "after": 1'),
            doc.replace("97000", "97000.0"),
            doc.replace("97000", "NaN"),
            doc.replace('"after": 1', '"after": -0'),
            "[" * 1500 + "]" * 1500,
            json.dumps(dict(sample(), now=NOW)),
            json.dumps(sample("publish")),
        ):
            self.assertEqual(r.run(bad, NOW), HOLD)
        self.assertEqual(r.run(doc.encode() + b"\r\n", NOW)["state"], "verify")

    def test_stdin_uses_process_time(self):
        def invoke(line):
            return subprocess.check_output(
                [sys.executable, "-B", str(ROOT / "tools" / "roster_reader.py")],
                input=line,
            )

        msg = json.dumps(sample(now=int(time.time()))).encode() + b"\n"
        self.assertEqual(json.loads(invoke(msg))["state"], "verify")
        self.assertEqual(json.loads(invoke(msg + msg)), HOLD)
        self.assertEqual(json.loads(invoke(b"\x80")), HOLD)


if __name__ == "__main__":
    unittest.main()
