"""Check the synthetic paired inputs, exact-SKU decisions and PHP evidence."""

import json
import unittest
from copy import deepcopy
from html.parser import HTMLParser
from unittest.mock import patch

from optional import lantern_bridge_variant as v


class Text(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.visible = []
        self.active = False
        self.feed(body)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.active = True

    def handle_endtag(self, tag):
        if tag == "body":
            self.active = False

    def handle_data(self, data):
        if self.active and data.strip():
            self.visible.append(data.strip())


class BridgeVariant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(v.subprocess, "run", side_effect=AssertionError),
            patch.object(v, "upstream", side_effect=AssertionError),
        ):
            cls.doc = v.load()

    def test_pairs(self):
        fixtures = list(v.scenarios())
        self.assertEqual(len(fixtures), 160)
        self.assertEqual(len({v.serialize(f) for f in fixtures}), 160)
        self.assertEqual(len(self.doc["pages"]), 156)
        for rows in self.doc["pages"]:
            want = [
                str(x)
                for sku, label, price, status in rows
                for x in (sku, label, price, "KRW", status)
            ]
            for name, body in v.render(rows).items():
                self.assertEqual(Text(body).visible, want, name)
            for name, body in v.profiles(rows).items():
                if name != "stale":
                    self.assertEqual(Text(body).visible, want, name)

    def test_independent_outcomes(self):
        results = self.doc["summary"]
        for mode in ("html", "micro", "flat"):
            self.assertEqual(results[mode]["baseline"], 0)
        for mode in ("dom", "group", "offers"):
            row = results[mode]
            self.assertEqual(
                [row["baseline"], row["correct"], row["wrong"]], [160, 32, 0]
            )
        for mode, correct, substitute, unavailable in (
            ("first", 16, 22, 0),
            ("label", 28, 20, 0),
            ("both", 32, 2, 0),
            ("incomplete", 32, 0, 64),
        ):
            row = results[mode]
            self.assertEqual(
                (row["correct"], row["substitute"], row["unavailable"]),
                (correct, substitute, unavailable),
            )
            self.assertEqual(row["wrong"], substitute + unavailable)
            self.assertEqual(row["selected"], correct + row["wrong"])
            self.assertEqual(row["missed"], 32 - correct)

    def test_same_label_after_removal(self):
        missing = [["B", "Large", 9500, "InStock"]]
        idx = self.doc["pages"].index(missing)
        observed = self.doc["observations"][idx]
        self.assertEqual(observed["both"], ["in_stock", 9500, ["B"]])
        self.assertEqual(observed["group"], ["out_of_stock", None, []])

    def test_dual_evidence(self):
        data = self.doc["stress"]
        self.assertEqual(
            data["normal"],
            {key: [32, 0] for key in ("dom", "group", "agree", "explicit")},
        )
        self.assertEqual(data["badge"]["dom"], [32, 64])
        self.assertEqual(data["badge"]["explicit"], [32, 0])
        self.assertEqual(data["layout"]["group"], [32, 0])
        self.assertEqual(data["layout"]["agree"], [0, 0])
        self.assertEqual(data["lag"]["dom"], [32, 0])
        self.assertEqual(data["lag"]["group"], [0, 0])
        self.assertEqual(data["unknown"]["group"], [32, 64])
        self.assertEqual(data["double"]["agree"], [32, 64])
        self.assertEqual(data["double"]["explicit"], [0, 0])
        self.assertEqual(data["stale"]["explicit"], [32, 64])

    def test_narrow_seller_proof(self):
        body = v.render([["A", "Large", 9900, "InStock"]])["group"]
        self.assertTrue(v.explicit(body, 9900))
        self.assertFalse(v.explicit(body, 10000))
        node = json.loads(body.split('application/ld+json">')[1].split("</script>")[0])
        node["hasVariant"] *= 2
        duplicate = (
            '<script type="application/ld+json">' + json.dumps(node) + "</script>"
        )
        for broken in (
            "",
            body + body,
            duplicate,
            body.replace("KRW", "USD"),
            body.replace('"sku":"A"', '"sku":"B","sku":"A"'),
            body.replace('"price":9900', '"price":"9900"'),
            body.replace('"size":"Large"', '"size":"Small"'),
            body.replace("InStock", "PreOrder"),
            body.replace('"sku":"A"', '"sku":"B"'),
        ):
            self.assertFalse(v.explicit(broken, 9900))

    def test_mutations(self):
        for key in (
            "sources",
            "upstream",
            "request_sha256",
            "pairs",
            "observations",
            "summary",
            "stress",
            "paired",
            "php",
        ):
            with self.subTest(key=key):
                doc = deepcopy(self.doc)
                if key in ("sources", "upstream"):
                    doc[key].pop(next(iter(doc[key])))
                elif key == "pairs":
                    doc[key].reverse()
                elif key == "observations":
                    doc[key][0]["dom"][1] += 1
                elif key == "summary":
                    doc[key]["group"]["correct"] = 0
                elif key == "stress":
                    doc[key]["stale"]["dom"][0] = True
                elif key == "paired":
                    doc[key][-1]["normal"]["dom"][0] = "in_stock"
                else:
                    doc[key] = "changed"
                with self.assertRaises(ValueError):
                    v.verify(doc)
