"""Offline checks over normalized observations, no temporary database required."""

import unittest
from copy import deepcopy

from optional import bouquet_woo as b


class BouquetWoo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = b.load()
        cls.summary = b.verify(cls.data)

    def test_next_equal_fields(self):
        for name in ("open-next", "retime-next"):
            groups = self.summary["pairs"][name]
            for n in b.SIZES:
                x = groups[str(n)]
                self.assertEqual(x["detail"]["calls"], n)
                self.assertEqual(x["list"]["calls"], 1)
                self.assertLess(x["list"]["body"], x["detail"]["body"])
                if n > 1:
                    self.assertLess(x["list"]["total"], x["detail"]["total"])
            self.assertGreater(groups["100"]["wrong_by_position"], 0)

    def test_price_html_and_identity(self):
        controls = b.one(self.data, "fields-time")
        api = b.one(self.data, "fields-all")
        self.assertEqual(b.normalized(controls), b.normalized(api))
        self.assertGreater(controls["bytes"], api["bytes"])
        for row in controls["rows"]:
            self.assertNotEqual(row["evening"]["instance"], row["next"]["instance"])

    def test_response_times_do_not_transfer(self):
        old = b.one(self.data, "open-both")
        now = b.one(self.data, "after-rewrite")
        match = b.index(old["rows"])[18]
        b.active(match, old, "next")
        with self.assertRaises(ValueError):
            b.active(match, now, "next")

    def test_reject_duplicate_or_wrong_item(self):
        r = b.one(self.data, "open-both")
        x = deepcopy(r["rows"][0])
        with self.assertRaises(ValueError):
            b.index([x, x])
        x["sku"] = "BQ-REPLACED"
        with self.assertRaises(ValueError):
            b.active(x, r, "next")

    def test_raw_fields_are_not_nested_projection(self):
        for suffix in ("", "-detail"):
            r = b.one(self.data, "fields-end" + suffix)
            self.assertEqual(
                self.data["shapes"][r["shape"]]["extensions"],
                ["offerwatch-evening", "offerwatch-next"],
            )
            self.assertIn("regular_at", r["rows"][0]["next"])

    def test_cost_control(self):
        s = self.summary
        self.assertEqual(s["sql100"]["off"], [56, 56])
        self.assertEqual(s["sql100"]["next"], [156, 156])
        self.assertEqual(s["probe_sql"], [156, 56, 56, 156, 153, 56, 56, 153])

    def test_spoiled_probe_price_fails(self):
        altered = self.data | {"probe": deepcopy(self.data["probe"])}
        altered["probe"][1]["rows"][0]["price"] = "1"
        with self.assertRaises(ValueError):
            b.verify(altered)

    def test_boundaries(self):
        self.assertEqual(b.one(self.data, "default")["headers"]["X-WP-TotalPages"], 10)
        self.assertEqual(b.one(self.data, "absent")["status"], 404)
        self.assertEqual(b.one(self.data, "too-many")["error"], "rest_invalid_param")
        self.assertEqual(len(b.one(self.data, "after-rewrite")["rows"]), 99)
        self.assertEqual(len(b.one(self.data, "after-sale-filter")["rows"]), 97)
