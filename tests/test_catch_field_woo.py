import json
import unittest

from optional import catch_field_woo as w
from optional import catch_field_woo_prefix as p


def first():
    return json.loads(w.FILE.read_bytes())


class FieldWoo(unittest.TestCase):
    def test_matches_new_and_does_not_repeat(self):
        stats = w.verify(first())
        for key in ("meta", "inline", "api"):
            self.assertEqual(
                stats["main"][key],
                {"calls": 5, "hits": 4, "held": 1, "old": 0, "missed": 0},
            )
            self.assertEqual(
                stats["faults"][key],
                {"calls": 1, "hits": 0, "held": 0, "old": 1, "missed": 2},
            )
        for key in ("price", "native"):
            self.assertEqual(stats["main"][key]["hits"], 1)
        self.assertEqual(stats["main"]["ld"]["hits"], 2)
        self.assertEqual(stats["main"]["ld"]["old"], 3)

    def test_identical_native_records_for_opposite_decisions(self):
        states = first()["cases"]
        for older, new in (
            ("resume", "renew"),
            ("reprice", "new_price"),
            ("shift", "new_period"),
            ("known", "same_price"),
        ):
            a, b = (states[n]["views"] for n in (older, new))
            self.assertEqual(a["page"]["ld_digest"], b["page"]["ld_digest"])
            self.assertEqual(
                a["api"]["without_extensions"], b["api"]["without_extensions"]
            )
            self.assertNotEqual(a["page-meta"]["meta"], b["page-meta"]["meta"])
            self.assertNotEqual(a["page-api"]["inline"], b["page-api"]["inline"])
            self.assertNotIn(older, w.TARGETS)
            self.assertIn(new, w.TARGETS)

    def test_same_stale_campaign_survives_cart_amount_check(self):
        stats = w.verify(first())
        table = {(event, cache): data for event, cache, *data in stats["cache"]}
        self.assertEqual(table["resume", "both"], [True, True, True])
        self.assertEqual(table["resume", "api"], [False, True, False])
        self.assertEqual(table["same_price", "api"], [True, False, False])
        self.assertEqual(table["same_price", "fresh"], [True, True, True])
        self.assertEqual(table["draft", "both"], [False, False, False])

    def test_no_guess_when_offer_cannot_be_checked(self):
        rows = first()["cases"]
        for method in ("meta", "inline", "api"):
            for label in ("missing", "draft", "ended", "stock"):
                self.assertIsNone(
                    w.candidate(method, rows["known"]["views"], rows[label]["views"])
                )
        cart = rows["same_price"]["cart"]
        self.assertFalse(w.checkout(95000, {**cart, "until": cart["end"] + 3630}))
        self.assertFalse(w.checkout(95000, rows["shipping"]["cart"]))
        self.assertFalse(w.checkout(96000, cart))

    def test_verify_rejects_data_drift(self):
        for path, replacement in [
            (("before", "orders"), 1),
            (("sources", "hook"), ""),
            (("cases", "draft", "views", "page", "status"), 200),
            (("cases", "ended", "views", "page-meta", "meta"), {}),
            (
                ("cases", "same_price", "views", "page-api", "inline", 3, "episode"),
                "E1",
            ),
            (("cases", "stock", "views", "page", "ld", 1), "InStock"),
            (("cases", "shipping", "cart", "fee"), 4000),
            (("summary", "main", "ld", "old"), 0),
        ]:
            with self.subTest(path=path):
                doc = first()
                obj = doc
                for k in path[:-1]:
                    obj = obj[k]
                obj[path[-1]] = replacement
                with self.assertRaises(ValueError):
                    w.verify(doc)

    def test_early_head_changes_prefix_only(self):
        doc = json.loads(p.FILE.read_bytes())
        found = p.verify(doc)
        self.assertEqual(found, doc["summary"])
        self.assertEqual(
            found,
            {
                "api": [0, 5, 5],
                "early": [5, 5, 5],
                "default": [0, 0, 0],
                "inline": [0, 0, 0],
            },
        )
        for name, row in doc["rows"].items():
            self.assertEqual(row["default"]["value"], row["early"]["value"])
            if name in ("missing", "ended"):
                self.assertIsNone(row["early"]["end"])
            else:
                self.assertEqual(row["early"]["value"], row["api"]["value"])
                self.assertLess(row["early"]["end"] * 100, row["default"]["end"])
        doc["rows"]["stock"]["early"]["value"][1] = True
        with self.assertRaises(ValueError):
            p.verify(doc)

    def test_tag_must_be_complete_unique_and_in_head(self):
        meta = '<meta name="ow-preview" content="E2" data-sku="SKU0000" data-start="11" data-end="21" data-price="95000" data-stock="1" data-currency="KRW">'

        def extract(body):
            return p.probe(
                "early",
                {
                    "product": True,
                    "theme": "ipsum",
                    "status": 200,
                    "body": "<html><head>한글" + body + "</html>",
                },
            )

        self.assertEqual(
            extract(meta + "</head>")["end"], len(("<html><head>한글" + meta).encode())
        )
        for bad in (
            meta[:-1] + "</head>",
            "</head>" + meta,
            meta + meta + "</head>",
            meta.replace("KRW", "USD") + "</head>",
        ):
            with self.assertRaises(ValueError):
                extract(bad)
