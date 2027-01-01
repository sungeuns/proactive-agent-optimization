"""Reconcile separately dispatched WooCommerce cart observations with feed evidence."""

import json
import unittest
from collections import Counter

from optional.woo import native_feed as lab


class NativeProductFeeds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(lab.REPORT.read_bytes())
        cls.rows = cls.raw["steps"]
        cls.retest = cls.raw["followup"]["steps"]

    def test_real_cart_path_and_controls(self):
        self.assertEqual(self.raw["versions"], self.raw["followup"]["versions"])
        self.assertEqual(self.raw["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(self.raw["versions"]["wordpress"], "7.2")
        self.assertEqual(self.raw["orders"], 0)
        self.assertEqual(self.raw["followup"]["orders"], 0)
        expected = (
            140000,
            140000,
            105000,
            90000,
            None,
            90000,
            105000,
            140000,
            140000,
            140000,
            140000,
            105000,
            90000,
            140000,
            90000,
            140000,
        )
        for run in (self.rows, self.retest):
            self.assertEqual([s["name"] for s in run], [n for n, _ in lab.SEQUENCE])
            for i, (s, total) in enumerate(zip(run, expected, strict=True)):
                product, cart = s["product"], s["cart"]
                self.assertEqual(product["limit"], 10)
                self.assertEqual(cart["total"], total)
                self.assertEqual(product["stock"], total is not None)
                self.assertEqual(product["sale"], i in {2, 3, 4, 5, 6, 11, 12, 14})
                self.assertEqual(
                    product["price"], 100000 if product["sale"] else 150000
                )
                if total is None:
                    self.assertEqual(cart["status"], "unavailable")
                else:
                    self.assertEqual(cart["status"], "ready")
                    self.assertTrue(cart["coupon_applied"])
                    self.assertEqual(cart["sku"], "UTC")
                    self.assertEqual(cart["discount"], 10000)
                    self.assertEqual(cart["shipping"], 15000 if total == 105000 else 0)
                    self.assertEqual(total, product["price"] - 10000 + cart["shipping"])

    def test_native_pages_and_identities(self):
        ids = set()
        for kind in ("rss2", "atom"):
            entries = []
            for i, s in enumerate(self.rows):
                group = s["feeds"][kind]
                self.assertIsNone(group["site"]["target"])
                self.assertEqual(group["site"]["count"], 1 if i < 9 else 2)
                self.assertEqual(group["head"]["count"], 2 if i < 10 else 10)
                if i < 10:
                    self.assertNotIn("second", group)
                    found = group["head"]["target"]
                else:
                    self.assertIsNone(group["head"]["target"])
                    self.assertEqual(group["second"]["count"], 4)
                    found = group["second"]["target"]
                self.assertIsNotNone(found)
                entries.append(found)
                ids.add(
                    (found["id"], found["link"], found["published"], found["title"])
                )
                modified = group["modified"]["target"]
                if i == 10:
                    self.assertIsNone(modified)
                else:
                    self.assertEqual(modified["entry"], found["entry"])
                    if i > 10:
                        self.assertEqual(modified["index"], 1)
                self.assertEqual(
                    found["updated"],
                    s["product"]["modified"] if kind == "atom" else None,
                )

            def changes(field, entries=entries):
                return {
                    i
                    for i in range(1, 16)
                    if entries[i][field] != entries[i - 1][field]
                }

            self.assertEqual(changes("visible"), {8})
            self.assertEqual(
                changes("entry"),
                {8} if kind == "rss2" else {2, 4, 5, 7, 8, 11, 13, 14, 15},
            )
        self.assertEqual(len(ids), 1)
        self.assertEqual(next(iter(ids))[3], "Example UTC")

    def test_etag_and_same_body_counterexamples(self):
        statuses = Counter()
        for kind in ("rss2", "atom"):
            prev = {}
            for i, s in enumerate(self.rows):
                for scope, page in s["feeds"][kind].items():
                    statuses[page["conditional"]] += 1
                    self.assertGreater(page["bytes"], 0)
                    self.assertRegex(page["body"], "^[0-9a-f]{64}$")
                    if scope not in prev:
                        self.assertIsNone(page["conditional"])
                        continue
                    prior = prev[scope]
                    unchanged = i in {1, 3, 6, 12}
                    self.assertEqual(page["conditional"], 304 if unchanged else 200)
                    self.assertEqual(page["etag"] == prior["etag"], unchanged)
                    self.assertEqual(
                        page["last_modified"] == prior["last_modified"], unchanged
                    )
                    if unchanged:
                        self.assertEqual(page["body"], prior["body"])
                    if scope == "head":
                        same_body = i not in {2, 4, 5, 7, 8, 10}
                        for field in ("body", "built"):
                            self.assertEqual(page[field] == prior[field], same_body)
                    if scope == "site":
                        self.assertEqual(page["body"] == prior["body"], i != 9)
                prev = s["feeds"][kind]
        self.assertEqual(statuses, Counter({200: 74, 304: 26, None: 8}))

    def test_extra_shipping_checks_and_reopened_products(self):
        found = {"atom": [], "plus_terms": []}
        cost = Counter()
        for i, s in enumerate(self.retest):
            self.assertEqual(s["cart"], self.rows[i]["cart"])
            self.assertEqual(
                s["terms"],
                {
                    "before_coupon": i in {3, 4, 5, 12, 13, 14, 15},
                    "minimum": 100000,
                    "fee": 15000,
                },
            )
            entry = s["feed"]["target"]
            if i == 10:
                self.assertIsNone(entry)
            else:
                self.assertEqual(entry["updated"], s["product"]["modified"])
            for lane, chosen in s["checks"].items():
                expected = i in {0, 2, 4, 5, 7, 8, 11, 13, 14, 15}
                if lane == "plus_terms":
                    expected |= i in {3, 6, 12}
                self.assertEqual(chosen is not None, expected)
                if chosen:
                    self.assertEqual(chosen, s["cart"])
                    cost[lane] += 1
                    if chosen["status"] == "ready" and chosen["total"] <= 100000:
                        found[lane].append(i)
        self.assertEqual(cost, Counter(atom=10, plus_terms=13))
        self.assertEqual(found, {"atom": [5, 14], "plus_terms": [3, 5, 12, 14]})

    def test_followup_retains_signals_without_reusing_cart_or_feed_times(self):
        statuses = Counter()
        for row, retest in zip(self.rows, self.retest, strict=True):
            feed = retest["feed"]
            statuses[feed["conditional"]] += 1
            self.assertEqual(
                feed["conditional"], row["feeds"]["atom"]["modified"]["conditional"]
            )
            if feed["target"] is not None:
                self.assertEqual(
                    feed["target"]["id"],
                    row["feeds"]["atom"]["modified"]["target"]["id"],
                )
        self.assertEqual(statuses, Counter({200: 11, 304: 4, None: 1}))

    def test_feed_parser_checks_membership_and_preserves_update(self):
        item = "http://offerwatch.invalid/example"
        body = f"""<feed xmlns="http://www.w3.org/2005/Atom">
        <updated>2026-10-01T10:30:00Z</updated><entry>
        <title>Example</title><id>{item}</id><link rel="alternate" href="{item}"/>
        <published>2026-09-01T10:30:00Z</published>
        <updated>2026-10-01T10:30:00Z</updated>
        <summary>Short</summary><content>Long</content></entry></feed>"""
        row = {
            "body": body,
            "ids": [42],
            "guid": item,
            "permalink": item,
            "limit": 10,
            "headers": {
                "Content-Type": "application/atom+xml; charset=UTF-8",
                "Last-Modified": "Thu, 01 Oct 2026 10:30:00 GMT",
                "ETag": "tag",
            },
        }
        data = lab.extract(row, "atom", 42)
        self.assertEqual(data["target"]["updated"], data["last_modified"])
        self.assertLess(data["target"]["published"], data["built"])
        for bad in (
            {"ids": []},
            {"ids": [43]},
            {"permalink": "mismatch"},
            {"guid": "other"},
        ):
            with self.assertRaises(RuntimeError):
                lab.extract(row | bad, "atom", 42)
