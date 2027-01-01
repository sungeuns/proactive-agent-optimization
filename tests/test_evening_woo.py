"""Guest-cart, Window identity and approval checks against the archived trial."""

import json
import unittest
from copy import deepcopy

from optional import evening_woo as lab
from tools.sale_times import Invalid, unique


class EarlierEnd(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes(), object_pairs_hook=unique)
        self.shops = [s["records"] for s in self.data["shops"]]

    def test_save_counts_and_cart_binding(self):
        self.assertEqual(
            lab.grade(self.data),
            {
                "carts": 26,
                "openings": 6,
                "end_changes": 11,
                "manual_saves": 86,
                "denials": 2,
                "jobs": 3,
            },
        )
        for rows in self.shops:
            for name, cart in (
                ("open", "opening_cart"),
                ("longer", "extension_cart"),
                ("shorter", "shorter_cart"),
                ("reopen", "reopen_cart"),
                ("admin_extend", "admin_cart"),
                ("further_change", "further_cart"),
            ):
                notice = rows[name]["signals"][0]
                w = rows[cart]["result"]["window"]
                self.assertEqual(
                    (w["instance"], w["from"], w["until"]),
                    (notice["instance"], notice["start"], notice["end"]),
                )
            self.assertEqual(
                rows["longer"]["signals"][0]["previous"],
                rows["open"]["signals"][0]["end"],
            )
            self.assertEqual(
                rows["shorter"]["signals"][0]["previous"],
                rows["longer"]["signals"][0]["end"],
            )
            self.assertNotEqual(
                rows["reopen"]["signals"][0]["instance"],
                rows["open"]["signals"][0]["instance"],
            )

    def test_prior_custom_field_regression(self):
        prior = json.loads(lab.REPORT.with_name("evening-woo-before.json").read_bytes())
        self.assertEqual(
            prior["plugin"],
            "2c3db2a919e66536df8fd1d0475c966fcf9c62503f27e015cc3b2d1718ffd138",
        )
        self.assertEqual([len(r["signals"]) for r in prior["rows"]], [1, 1])
        for rows in self.shops:
            for key in (
                "meta_and_end",
                "modify_meta",
                "delete_meta",
                "amount_and_end",
                "note_and_end",
                "changed_start",
                "shift_again",
                "description",
                "same",
                "cancel",
                "guest_denied",
                "plan",
            ):
                self.assertEqual(rows[key]["signals"], [])

    def test_delayed_start_misses_first_manual_correction(self):
        handled, missed = self.shops
        for rows in self.shops:
            self.assertEqual(rows["effective"]["result"]["total"], 100000)
            self.assertEqual(rows["expired"]["result"]["total"], 113500)
            self.assertEqual(
                rows["manual_cart"]["result"]["window"]["until"],
                rows["manual_extension"]["after"]["end"],
            )
            self.assertEqual(
                rows["further_change"]["signals"][0]["previous"],
                rows["manual_extension"]["after"]["end"],
            )
        self.assertTrue(handled["manual_extension"]["signals"])
        self.assertFalse(missed["manual_extension"]["signals"])
        self.assertEqual(handled["job_start"]["signals"], [])
        self.assertEqual(missed["job_end"]["signals"], [])

    def test_no_unrelated_signals_or_observer_write(self):
        for rows in self.shops:
            for key in (
                "guest_save",
                "production",
                "bad",
                "other",
                "absent",
                "disabled",
                "unlisted",
                "actor",
                "race",
                "status",
                "sku",
                "stock_status",
                "catalog_visibility",
                "paired_baseline",
            ):
                self.assertFalse(rows[key]["signals"])
            self.assertEqual(rows["paired_both"]["writes"], 9)
            self.assertEqual(rows["paired_both"]["jobs"], 1)

    def test_reject_inconsistent_observations(self):
        for case in (
            "price",
            "previous",
            "time",
            "instance",
            "cart",
            "write",
            "schema",
        ):
            d = deepcopy(self.data)
            rows = d["shops"][0]["records"]
            signal = rows["longer"]["signals"][0]
            if case == "price":
                signal["price"] = 97500
            elif case == "previous":
                signal["previous"] = 0
            elif case == "time":
                signal["read"] = signal["end"]
            elif case == "instance":
                signal["instance"] = rows["reopen"]["signals"][0]["instance"]
            elif case == "cart":
                rows["opening_cart"]["result"]["total"] += 1
            elif case == "write":
                rows["paired_both"]["via"] += 1
            elif case == "schema":
                rows["manual_cart"]["result"]["window"]["until"] += 1
            with self.subTest(case=case), self.assertRaises(Invalid):
                lab.grade(d)


if __name__ == "__main__":
    unittest.main()
