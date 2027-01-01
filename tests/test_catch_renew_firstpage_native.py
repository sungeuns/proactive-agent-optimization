import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_firstpage_native as native


class NativeProductDelta(unittest.TestCase):
    def setUp(self):
        self.store = json.loads(native.RAW.read_bytes())[0]
        self.race = self.store["race"]
        self.final = self.store["final"]
        self.filters = {
            "date_column": "modified",
            "after": native.iso(self.race["t"] - 1) + "Z",
        }

    def test_all_stores(self):
        verified = native.frozen()
        self.assertEqual(verified["total_dispatches"], 148)
        self.assertEqual(verified["total_products_seeded"], 720)
        result = verified["per_run"]
        self.assertEqual(result["dispatches"], 74)
        self.assertEqual(
            [r["counts"]["gmt_overlap"] for r in result["stores"]], [5, 0, 120]
        )
        for r in result["stores"]:
            self.assertEqual((r["strict"], r["overlap"], r["current_sale"]), (1, 5, 4))
            self.assertFalse(r["flash_recovered"])
            self.assertFalse(r["withdrawal_visible_in_delta"])
            self.assertEqual((r["shift_duplicates"], r["shift_missing"]), (1, 1))

    def test_charge_both_reads_and_initial_download(self):
        report = native.evaluate(self.store)
        c = report["cost"]
        self.assertEqual(c["verified"], {"requests": 2, "bytes": 3468, "gzip": 534})
        self.assertEqual(c["shift_and_restart"]["requests"], 6)
        self.assertGreater(c["shift_and_restart"]["gzip"], c["fields"]["gzip"])
        self.assertLess(c["active"]["gzip"], c["verified"]["gzip"])
        self.assertGreater(report["fields_over_verified"]["bytes"], 10)
        self.assertLess(report["fields_over_verified"]["gzip"], 2)
        self.assertLess(report["cold_ratio"]["bytes"], 2)

    def test_reject_shift_and_incomplete_pages(self):
        clean = self.final["restart"]
        duplicate = deepcopy(clean)
        duplicate[1]["rows"][0] = duplicate[0]["rows"][1]
        for pages in (
            [],
            clean[1:],
            clean[:-1],
            self.race["shift"],
            duplicate,
            clean[::-1],
        ):
            with self.assertRaises(ValueError):
                native.scan(pages, size=2, **self.filters)
        self.assertEqual(len(native.scan(clean, size=2, **self.filters)), 5)

    def test_disagreeing_second_read(self):
        for key, value in (
            ("last", self.race["first"]["last"]),
            ("sha256", "0" * 64),
            ("status", 429),
            ("total", 4),
        ):
            other = deepcopy(self.final["confirm"])
            other[0][key] = value
            with self.assertRaises(ValueError):
                native.confirmed(self.final["overlap"], other, self.race["t"])

    def test_reject_same_timestamp_with_different_price(self):
        self.final["confirm"][0]["rows"][1][1] = 90000
        with self.assertRaises(ValueError):
            native.confirmed(
                self.final["overlap"], self.final["confirm"], self.race["t"]
            )

    def test_wrong_date_column(self):
        self.final["overlap"][0]["query"]["date_column"] = "modified_gmt"
        with self.assertRaises(ValueError):
            native.evaluate(self.store)

    def test_require_real_flash_control(self):
        self.race["flash"]["rows"][0][1] = 40000
        with self.assertRaises(ValueError):
            native.evaluate(self.store)

    def test_reject_tampered_record(self):
        with (
            patch.dict(native.PINS, {native.RAW: "f" * 64}),
            self.assertRaises(ValueError),
        ):
            native.frozen()


if __name__ == "__main__":
    unittest.main()
