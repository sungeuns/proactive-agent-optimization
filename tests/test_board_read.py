"""Check digest-only observations against the archived Woo responses and publisher."""

import json
import unittest
from copy import deepcopy
from itertools import product

from optional import board_read as a
from tools import board


class BoardReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(a.REPORT.read_bytes())
        cls.data = a.board_replay.prepare()

    def test_actual_publisher_and_no_raw_payload(self):
        a.verify(self.saved)
        self.assertEqual((self.saved["gets"], self.saved["reads"]), (24, 4))
        self.assertEqual(len(self.saved["evidence"]), 24)
        self.assertEqual(len(self.saved["results"]), 24)
        for item, (phase, kind) in zip(
            a.pages(self.data), product(a.PHASES, a.MEDIA), strict=True
        ):
            value = self.data[phase]["board"]
            expected = (
                board.encode(value)
                if kind == "json"
                else board.visible(value, html=kind == "html")
            )
            self.assertEqual(item["body"].encode(), expected)
        for field in (
            "BOARD-",
            "offerwatch.invalid",
            "guest",
            "offerwatch-delivery",
            "<pre>",
            '"rows"',
        ):
            self.assertNotIn(field, a.REPORT.read_text())

    def test_exact_totals_expiries_and_last_sku(self):
        for phase, n, below in [("shipping", 100, 62), ("stock", 97, 60)]:
            actual = self.data[phase]["board"]
            self.assertEqual(actual["rows"][-1][:4], [109, "BOARD-100", 98500, 3000])
            for kind, mode, limit in product(a.MEDIA, a.MODES, ("4096", "default")):
                key = f"{phase}/{kind}/{mode}/{limit}"
                r = self.saved["results"][key]
                cut = kind == "json" and limit == "4096"
                self.assertEqual((r["available"], r["after_read"]), (n, n))
                self.assertEqual(r["exact"], 42 if cut else n)
                self.assertEqual(r["last"], not cut)
                self.assertEqual(r["id100"], not cut)
                self.assertEqual(r["at_most_100000"], 27 if cut else below)
                self.assertEqual(r["full_at_most_100000"], below)
                self.assertEqual(
                    a.rows(a.complete(actual, kind, mode), kind), actual["rows"]
                )
        self.assertEqual(
            [i for i, v in self.data["stock"]["carts"].items() if v is None],
            [10, 12, 18],
        )

    def test_json_prefix_is_not_a_complete_document(self):
        for x in self.saved["evidence"]:
            if x["truncated"]:
                self.assertEqual(x["extractor"], "json")
                self.assertEqual(len(x["reads"]), 1)
                self.assertEqual(x["limit"], 4096)
                value = self.data[a.PHASES[x["i"] // 3]]["board"]
                prefix = a.complete(value, "json", x["mode"])[: x["inline"]]
                with self.assertRaises(json.JSONDecodeError):
                    json.loads(prefix)
                self.assertEqual(a.rows(prefix, "json"), value["rows"][:42])
            else:
                self.assertEqual(x["reads"], [])
                self.assertEqual(x["inline_sha256"], x["full_sha256"])

    def test_changed_digest_or_summary(self):
        for field, value in [
            ("inline_sha256", "bad"),
            ("gets", 0),
            ("truncated", True),
            ("bytes", 1),
        ]:
            changed = deepcopy(self.saved)
            changed["evidence"][0][field] = value
            with self.assertRaises(ValueError):
                a.verify(changed)
        changed = deepcopy(self.saved)
        changed["results"]["shipping/html/text/4096"]["last"] = False
        with self.assertRaises(ValueError):
            a.verify(changed)
