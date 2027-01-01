"""Recheck generated native offers and actual processor evidence without a web server."""

import json
import unittest
from copy import deepcopy

from optional import unsignalled_agent as a


class UnsignalledAgent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(a.REPORT.read_bytes())
        cls.capture = cls.data["capture"]
        cls.scores = cls.data["scores"]

    def test_hash_replay(self):
        self.assertEqual(a.report(self.capture), self.data)
        self.assertEqual(
            self.data["summary"],
            {
                "cases": 276,
                "unique": 103,
                "scripts": 50,
                "native_distinct": 9,
                "get": 206,
            },
        )

    def test_only_script_differs_and_no_shipping_rate(self):
        for key, f in zip(self.capture["lookup"], a.facts(), strict=True):
            script = self.capture["native"][key]
            for label, plain in [("native", "plain"), ("both", "row")]:
                self.assertEqual(
                    a.page(f, script, label).replace(script, ""),
                    a.page(f, script, plain),
                )
            self.assertEqual(a.machine(a.blocks(script), f["sku"]), (f["unit"], None))
            enriched = a.blocks(a.page(f, script, "rate"))
            self.assertEqual(
                a.machine(enriched, f["sku"]), (f["unit"], f["unit"] + f["freight"])
            )

    def test_cart_vs_price_rule_and_fee(self):
        s = self.scores
        self.assertEqual(s["plain"]["unit"]["above"], 19)
        rule = s["plain"]["rule"]
        for style, key in [
            ("native", "cross"),
            ("row", "line"),
            ("both", "visible"),
            ("rate", "ld_total"),
        ]:
            self.assertEqual(s[style][key], rule)
        self.assertEqual(
            rule,
            {
                "n": 40,
                "target": 12,
                "known": 40,
                "exact": 35,
                "low": 14,
                "hit": 11,
                "wrong_amount": 1,
                "above": 2,
                "miss": 0,
            },
        )
        self.assertEqual(s["full"]["line"]["hit"], 12)
        self.assertEqual(s["full"]["line"]["exact"], 40)

    def test_shipping_not_in_visible_price(self):
        s = self.scores
        self.assertEqual(s["wait_native"]["cross"]["known"], 0)
        self.assertEqual(s["wait_rate"]["visible"]["known"], 0)
        self.assertEqual(s["wait_rate"]["ld_total"], s["wait_row"]["visible"])
        self.assertEqual(s["wait_rate"]["ld_total"]["exact"], 7)

    def test_conflicting_amount_duplicate_or_wrong_sku(self):
        for style in a.CHALLENGE:
            self.assertEqual(self.scores[style]["cross"]["known"], 0)
        self.assertEqual(self.scores["stale"]["visible"]["hit"], 1)
        self.assertEqual(self.scores["stale"]["ld_total"]["miss"], 1)

    def test_unchanged_markup_and_price_crossings(self):
        change = self.data["changes"]
        self.assertEqual(
            change["native_script"],
            {
                "pairs": 35,
                "changed": 33,
                "hidden": 17,
                "entered": 8,
                "missed": 4,
                "extra": 0,
            },
        )
        self.assertEqual(change["plain"], change["shipping_script"])
        self.assertEqual(change["both"]["hidden"], 5)
        self.assertEqual(change["full"]["hidden"], 0)

    def test_tampered_agent_observation(self):
        for mode in ("default", "text", "dom"):
            c = deepcopy(self.capture)
            c["rows"][0][mode]["sha"] = "0" * 64
            with self.assertRaises(ValueError):
                a.report(c)
        c = deepcopy(self.capture)
        c["rows"][1]["dom"]["scripts"] = []
        with self.assertRaises(ValueError):
            a.report(c)
