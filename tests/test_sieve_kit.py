"""Check the standalone reader and reconcile fees-only timing with every quote."""

import io
import json
import subprocess
import unittest
import zipfile
from collections import Counter

from optional import sieve
from tools import sieve_kit as kit
from tools import sieve_page as page


class SieveKit(unittest.TestCase):
    def test_standalone_files(self):
        body = kit.package()
        self.assertEqual(body, kit.package())
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIsNone(z.testzip())
            start = z.read("OfferWatch-Sieve/START.ko.md")
            self.assertNotIn(b"](../", start)
            self.assertEqual(len(z.infolist()), 5)
            html = z.read("OfferWatch-Sieve/docs/sieve.ko.html")
            self.assertEqual(html, page.PAGE.read_bytes())
            self.assertEqual(html, page.build())
            self.assertNotIn(b"<script src=", html)
            self.assertIn(b"connect-src 'none'", html)

    def test_consumer_replay(self):
        data = sieve.load()
        for store, shop in zip(page.measured(), data["shops"], strict=True):
            cmd = [
                "node",
                "-e",
                (
                    'const fs=require("node:fs"),{parse,audit}=require("./tools/sieve.cjs");'
                    'process.stdout.write(JSON.stringify(audit(parse(fs.readFileSync(0,"utf8")))))'
                ),
            ]
            response = subprocess.run(
                cmd,
                cwd=kit.ROOT,
                input=json.dumps(store),
                text=True,
                check=True,
                capture_output=True,
            )
            cases = shop["cases"]
            posts = [
                [rev, k, x]
                for rev, case in enumerate(cases, 1)
                for k, x in case["issued"]
            ]
            for mode, summary in json.loads(response.stdout).items():
                self.assertEqual(summary["posts"], posts)
                expected = sum(
                    len(c["seller"][mode][2]) for c in cases if mode in c["seller"]
                )
                self.assertEqual(summary["carts"], expected)

    def test_price_change_is_not_a_shipping_trigger(self):
        data = sieve.load()
        events = Counter()
        for shop in data["shops"]:
            prev = {f"X{i:02d}": (9700 + i, 301) for i in range(48)}
            for c in shop["cases"]:
                for k, unit, *_ in c["items"]:
                    fee = c["seller"]["full"][2][k][-1] - unit
                    a, b = prev[k]
                    category = (
                        "both"
                        if a != unit and b != fee
                        else "fee"
                        if b != fee
                        else "unit"
                        if a != unit
                        else "same"
                    )
                    prev[k] = (unit, fee)
                    events["view", category] += 1
                    if k in dict(c["issued"]):
                        events["post", category] += 1
                    for p in ("json", "table", "retry"):
                        if p in c["buyer"] and k in c["buyer"][p][2]:
                            events[p, category] += 1
        for p, values in {
            "view": [759, 99, 237, 441],
            "post": [266, 22, 128, 4],
            "json": [58, 4, 33, 0],
            "table": [58, 4, 33, 0],
            "retry": [64, 4, 17, 0],
        }.items():
            self.assertEqual(
                [events[p, k] for k in ("fee", "unit", "both", "same")], values
            )
