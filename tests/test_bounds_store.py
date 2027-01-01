"""Guest decisions can be checked from the receipt archive alone."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256
from html.parser import HTMLParser
from itertools import pairwise

from optional import bounds_store as store


class Price(HTMLParser):
    def __init__(self):
        super().__init__()
        self.deleted = False
        self.in_amount = False
        self.values = []

    def handle_starttag(self, tag, attrs):
        if tag == "del":
            self.deleted = True
        if tag == "bdi":
            self.in_amount = True

    def handle_endtag(self, tag):
        if tag == "del":
            self.deleted = False
        if tag == "bdi":
            self.in_amount = False

    def handle_data(self, data):
        if not self.deleted and self.in_amount and data != "₩":
            self.values.append(int(data.replace(",", "")))


class PublicCollection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = store.OUT.read_bytes()
        if sha256(raw).hexdigest() != store.PIN:
            raise AssertionError("Expected the signed-off local guest archive")
        cls.data = json.loads(raw)

    def test_current_html_and_public_number_reconcile_one_guest_cart(self):
        summary = store.verify(self.data)
        self.assertEqual(summary["responses"], 24)
        self.assertEqual(summary["bytes"], 50330)
        self.assertEqual(summary["available"], 118)
        self.assertEqual(summary["unavailable"], 2)
        html_bytes = 0
        for panel in self.data["scenes"].values():
            for frame in panel:
                for p in frame["products"]:
                    sku = p["sku"]
                    parser = Price()
                    html = frame["html"][sku]
                    html_bytes += len(html.encode("utf8"))
                    parser.feed(html)
                    parser.close()
                    self.assertEqual(parser.values, [int(p["prices"]["price"])])
                    receipt = frame["carts"][sku]
                    if not p["is_in_stock"]:
                        self.assertEqual(receipt["status"], "unavailable")
                        self.assertIsNone(receipt["total"])
                    else:
                        self.assertEqual(receipt["status"], "ready")
                        self.assertEqual(
                            receipt["total"] - receipt["shipping"], parser.values[0]
                        )
        self.assertEqual(html_bytes, 30640)

    def test_public_price_alone_misses_a_change_in_checkout_terms(self):
        prior, current = self.data["scenes"]["A"][2:4]
        a = "A1"
        self.assertEqual(prior["products"][1], current["products"][1])
        self.assertEqual(prior["html"][a], current["html"][a])
        self.assertEqual(prior["carts"][a]["total"], 103000)
        self.assertEqual(current["carts"][a]["total"], 100000)
        self.assertNotIn("shipping", current["products"][1])

    def test_identical_public_snapshots_can_hide_a_first_match(self):
        comparable = same = changed = gained = lost = 0
        first = []
        for panel in self.data["scenes"].values():
            seen = set()
            for a, b in pairwise(panel):
                for x, y in zip(a["products"], b["products"], strict=True):
                    sku = x["sku"]
                    before = a["carts"][sku]["total"]
                    after = b["carts"][sku]["total"]
                    if (
                        before is not None
                        and before <= 100000
                        and int(x["prices"]["price"]) <= 97000
                    ):
                        seen.add(sku)
                    if before is None or after is None:
                        continue
                    comparable += 1
                    if x != y or a["html"][sku] != b["html"][sku]:
                        continue
                    same += 1
                    if before == after:
                        continue
                    changed += 1
                    if int(y["prices"]["price"]) > 97000:
                        continue
                    if before > 100000 >= after:
                        gained += 1
                        if sku not in seen:
                            first.append((sku, b["step"]))
                    if before <= 100000 < after:
                        lost += 1
        self.assertEqual((comparable, same, changed, gained, lost), (106, 82, 8, 2, 1))
        self.assertEqual(first, [("A1", 3)])

    def test_failed_collection_or_drift_cannot_pass(self):
        for mutate in [
            lambda f: f.update(pages=2),
            lambda f: f.update(total=4),
            lambda f: f.update(status=403),
            lambda f: f.update(bytes=0),
            lambda f: f.update(cartMs=f["validUntil"]),
            lambda f: f.update(observedAt=f["begin"] - 1),
            lambda f: f["products"][0].update(id=99),
            lambda f: f["products"][0].update(is_on_backorder=True),
            lambda f: f["products"][0].update(has_options=True),
            lambda f: f["products"][0].update(is_in_stock=False),
            lambda f: f["products"][0]["prices"].update(currency_code="USD"),
            lambda f: f["carts"]["A0"].update(total=99999),
            lambda f: f["html"].update(A0=f["html"]["A2"]),
            lambda f: f["products"].reverse(),
        ]:
            data = deepcopy(self.data)
            mutate(data["scenes"]["A"][2])
            with self.assertRaises(ValueError):
                store.verify(data)

    def test_drop_clocks_only_after_validation(self):
        other = deepcopy(self.data)
        for panel in other["scenes"].values():
            for f in panel:
                for name in ["begin", "observedAt", "validUntil", "cartMs"]:
                    f[name] += 60000
        self.assertEqual(store.series(other), store.series(self.data))
        other["scenes"]["A"][2]["begin"] = other["scenes"]["A"][1]["validUntil"] - 1
        with self.assertRaises(ValueError):
            store.series(other)
        other = deepcopy(self.data)
        other["orders"] = 1
        with self.assertRaises(ValueError):
            store.series(other)
