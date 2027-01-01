"""Recheck synthetic HTTP measurements without starting a web server."""

import json
import unittest

from optional import catch_renew_watchlist_native as study
from optional.catch_renew_watchlist_native_live import shop


class NativeWatchlist(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(study.RAW.read_bytes())
        self.ids = self.doc["ids"]
        self.cost = self.doc["cost"]

    def test_inputs_and_capture(self):
        checked = study.check()
        self.assertEqual(checked["products"], 100)
        self.assertEqual(checked["clients"], 3)
        self.assertEqual(checked["carts"]["cartChanges"], 2)
        self.assertEqual(checked["carts"]["publicChanges"], 0)
        self.assertEqual(self.doc["guards"], [404, 404])
        for raw in (study.RAW, study.FIRST):
            data = raw.read_bytes().lower()
            for field in (
                b"http:",
                b"https:",
                b"token",
                b"nonce",
                b"cookie",
                b"postcode",
                b"@",
                b"x-ow-lab",
                b"password",
                b"digest",
                b"/tmp/",
            ):
                self.assertNotIn(field, data)

    def test_strong_baseline(self):
        counts = study.cost(self.cost, self.ids)
        self.assertEqual([x["gets"] for x in counts.values()], [300, 3, 3])
        self.assertLess(counts["watch"]["bodyBytes"], counts["collection"]["bodyBytes"])
        self.assertTrue(
            all(x["sessions"] == x["privateHeaders"] == 0 for x in counts.values())
        )

    def test_preload_reduces_sql_without_losing_fields(self):
        report = study.check()
        earlier = report["beforePreload"]["cost"]["watch"]
        current = report["cost"]["watch"]
        self.assertLess(current["sql"], earlier["sql"])
        self.assertLess(current["sql"], report["cost"]["collection"]["sql"])
        self.assertEqual(current["bodyBytes"], earlier["bodyBytes"])

    def test_session_creation_rejected(self):
        self.cost["samples"][2]["sessionCount"] = 1
        with self.assertRaises(ValueError):
            study.cost(self.cost, self.ids)

    def test_inclusive_display_and_exclusive_deadline(self):
        rows = self.doc["boundary"]
        self.assertEqual(rows[3]["store"][3], 95000)
        self.assertEqual(rows[3]["watch"][6:], [None] * 3)
        rows[3]["watch"][6:] = rows[2]["watch"][6:]
        with self.assertRaises(ValueError):
            study.boundary(rows, self.ids[0])

    def test_late_response_rejected(self):
        rows = self.doc["boundary"]
        rows[2]["watchDone"] = rows[3]["sent"]
        with self.assertRaises(ValueError):
            study.boundary(rows, self.ids[0])

    def test_missing_stock_or_wrong_freight_rejected(self):
        for i, field, value in [(0, 4, 0), (1, 3, 95001), (2, 4, 4999), (2, 6, 95001)]:
            with self.subTest(i=i, field=field):
                data = json.loads(study.RAW.read_bytes())["cost"]
                data["samples"][i]["rows"][0][field] = value
                with self.assertRaises(ValueError):
                    study.cost(data, self.ids)

    def test_private_header_rejected(self):
        self.cost["samples"][2]["observations"][0][2] = 1
        with self.assertRaises(ValueError):
            study.cost(self.cost, self.ids)

    def test_missing_request_rejected(self):
        self.cost["samples"][0]["metrics"].pop()
        with self.assertRaises(ValueError):
            study.cost(self.cost, self.ids)

    def test_saved_change_rejected(self):
        carts = self.doc["carts"]
        carts["expiredCoupon"]["reads"][1]["unchanged"] = False
        with self.assertRaises(ValueError):
            study.carts(carts, self.ids)

    def test_missing_cart_control_rejected(self):
        carts = self.doc["carts"]
        carts["draft"]["after"] = carts["draft"]["before"]
        with self.assertRaises(ValueError):
            study.carts(carts, self.ids)

    def test_invalid_count(self):
        for count in (True, 1.0, 0, 101):
            with self.assertRaises(ValueError), shop(count):
                self.fail("invalid fixture accepted")
