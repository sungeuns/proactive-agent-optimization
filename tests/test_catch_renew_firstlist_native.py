import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_firstlist_native as native


class StoreListEvidence(unittest.TestCase):
    def setUp(self):
        self.store = json.loads(native.RAW.read_bytes())[0]
        self.t = self.store["race"]["t"]
        self.params = native.after(self.t - 1)
        self.fixed = self.store["fixed"]

    def test_repeated_guest_reads(self):
        report = native.frozen()
        self.assertEqual(report["total_dispatches"], 208)
        self.assertEqual(report["total_products_seeded"], 480)
        utc, seoul = report["per_run"]
        self.assertEqual(
            [utc["modified_gmt_overlap"], seoul["modified_gmt_overlap"]], [7, 0]
        )
        for row in (utc, seoul):
            self.assertEqual((row["modified_strict"], row["modified_overlap"]), (0, 7))
            self.assertEqual(row["stock_only_transitions"], [False, True])
            self.assertEqual(row["hidden_missing_from_watch"], 1)
            self.assertTrue(row["watch_header_advanced_without_match"])

    def test_balanced_same_second_swap_can_pass_page_checks(self):
        pages = self.store["race"]["available"]
        rows = native.scan(pages, self.t, size=2, **self.params, **native.IN_STOCK)
        self.assertEqual(len(native.candidates(rows)), 6)
        with self.assertRaises(ValueError):
            native.confirmed(pages, self.fixed["available"], self.t)
        race = native.evaluate(self.store)["race"]
        self.assertEqual(
            race["filtered_first_pass"], {"correct": 4, "stale": 2, "missed": 1}
        )
        self.assertEqual(
            race["filtered_after_restart"], {"correct": 5, "stale": 0, "missed": 0}
        )
        self.assertEqual(race["sale_out_of_stock"], 1)
        self.assertEqual(
            race["filtered_first_plus_two_complete_rereads"],
            {"requests": 9, "bytes": 6243, "gzip": 2040},
        )

    def test_without_stock_filter_race_creates_visible_drift(self):
        with self.assertRaises(ValueError):
            native.scan(self.store["race"]["plain"], self.t, size=2, **self.params)
        race = native.evaluate(self.store)["race"]
        self.assertEqual((race["plain_duplicates"], race["plain_missing"]), (1, 1))

    def test_id_list_and_targeted_read_charge_all_pages(self):
        result = native.evaluate(self.store)
        for phase, size, watch, requests, compressed in (
            ("sparse", 7, 7, 2, 336),
            ("busy", 108, 8, 3, 573),
            ("editorial", 100, 0, 1, 206),
        ):
            group = result[phase]
            self.assertEqual((group["listed"], group["watched_in_list"]), (size, watch))
            cost = group["cost"]["ids_then_details"]
            self.assertEqual((cost["requests"], cost["gzip"]), (requests, compressed))
        self.assertEqual(result["busy"]["cost"]["delta"]["gzip"], 914)
        self.assertEqual(result["sparse"]["cost"]["delta"]["gzip"], 287)

    def test_metadata_and_id_only_projection_validation(self):
        for key, bad in (
            ("status", 429),
            ("last", self.t + 1),
            ("total", 107),
            ("pages", 1),
            ("bytes", 1),
            ("gzip", 1),
            ("sha256", "a" * 64),
        ):
            pages = deepcopy(self.store["busy"]["ids"])
            pages[1][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                native.scan(pages, pages[0]["last"], fields="id", **self.params)

    def test_reject_duplicate_reordering_and_missing_page(self):
        rows = self.fixed["available"]
        dup = deepcopy(rows)
        dup[-1]["rows"][0] = dup[0]["rows"][0]
        shuffled = deepcopy(rows)
        shuffled[-1]["rows"].reverse()
        for pages in ([], dup, shuffled, rows[:-1], rows[::-1]):
            with self.assertRaises(ValueError):
                native.scan(pages, self.t, size=2, **self.params, **native.IN_STOCK)

    def test_reject_stale_stock_or_price_despite_matching_header(self):
        for col, bad in ((3, False), (1, 100000), (3, 1)):
            pages = deepcopy(self.fixed["confirm"])
            pages[0]["rows"][0][col] = bad
            with self.assertRaises(ValueError):
                native.confirmed(self.fixed["available"], pages, self.t)

    def test_empty_intersection_must_not_trigger_include(self):
        self.store["editorial"]["details"] = self.fixed["details"]
        with self.assertRaises(ValueError):
            native.evaluate(self.store)

    def test_id_followup_must_match_intersection_and_snapshot(self):
        self.fixed["details"][0]["query"]["include"].append(self.store["seed"][7])
        with self.assertRaises(ValueError):
            native.evaluate(self.store)

    def test_disallow_inferred_stock_when_missing(self):
        self.store["hidden"]["watch"] = self.fixed["watch"]
        with self.assertRaises(ValueError):
            native.evaluate(self.store)

    def test_reject_wrong_capture_digest(self):
        with (
            patch.dict(native.PINS, {native.REPEAT: "0" * 64}),
            self.assertRaises(ValueError),
        ):
            native.frozen()


if __name__ == "__main__":
    unittest.main()
