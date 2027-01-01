"""Offline archive checks for the two missed WooCommerce observations."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256

from optional import rejoin_store as store


class RejoinStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = store.OUT.read_bytes()
        if sha256(raw).hexdigest() != store.PIN:
            raise AssertionError("Use the recorded pair of independent captures")
        cls.data = json.loads(raw)
        cls.rows = cls.data["rows"]

    def test_first_available_after_two_missed_windows(self):
        found = store.check(self.data)
        self.assertEqual(
            found["first"], {"A0": 4, "A1": 3, "A2": 4, "A3": 5, "A4": None}
        )
        valid = []
        for row in self.rows:
            valid.append(
                [
                    sku
                    for sku, cart in row["carts"].items()
                    if cart["status"] == "ready"
                    and cart["total"] <= 100000
                    and cart["total"] - cart["shipping"] <= 97000
                ]
            )
        self.assertEqual(valid, found["eligible"])
        self.assertEqual(list(map(len, valid)), [0, 4, 4, 1, 3, 4, 4, 0])
        self.assertTrue(all("A4" not in group for group in valid))
        self.assertEqual(self.rows[0], self.rows[7])
        self.assertEqual(self.data["orders"], 0)

    def test_price_html_alone_does_not_show_the_reversal(self):
        r = self.rows
        self.assertEqual(r[1], r[2])
        self.assertEqual(r[1], r[5])
        self.assertEqual(r[1], r[6])
        self.assertEqual(len({x["html"]["A0"] for x in r[1:7]}), 1)
        self.assertEqual(
            [x["carts"]["A0"]["total"] for x in r[2:5]], [100000, 103000, 100000]
        )
        self.assertEqual(r[3]["carts"]["A1"]["total"], 99000)
        self.assertEqual(r[4]["html"]["A3"], r[5]["html"]["A3"])
        self.assertEqual(r[4]["carts"]["A3"]["status"], "unavailable")
        self.assertEqual(r[5]["carts"]["A3"]["total"], 100000)
        self.assertEqual(sum(c["count"] for x in r for c in x["carts"].values()), 39)

    def test_stale_or_substituted_evidence_rejected(self):
        for step, source, section in [
            (3, 2, "meter"),
            (3, 2, "html"),
            (3, 2, "carts"),
            (4, 5, "carts"),
            (7, 6, "meter"),
        ]:
            with self.subTest(step=step, section=section):
                data = deepcopy(self.data)
                data["rows"][step][section] = self.rows[source][section]
                with self.assertRaises(ValueError):
                    store.check(data)

    def test_missed_or_misidentified_product_rejected(self):
        data = deepcopy(self.data)
        data["rows"][3]["meter"]["products"][1]["sku"] = "A3"
        with self.assertRaises(ValueError):
            store.check(data)
        data = deepcopy(self.data)
        del data["rows"][4]["carts"]["A3"]
        with self.assertRaises(ValueError):
            store.check(data)
        with self.assertRaises(ValueError):
            store.check({**self.data, "rows": self.rows[1:]})
