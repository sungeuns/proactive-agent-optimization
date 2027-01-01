"""Native option discovery replay. No PHP, network or running store required."""

import json
import unittest

from optional import variant_catalog as lab


class NativeVariants(unittest.TestCase):
    def setUp(self):
        self.log = json.loads(lab.OUT.read_bytes())
        self.rows = {(r["size"], r["stage"]): r for r in self.log["panels"]}

    def test_frozen_record_and_strong_baseline(self):
        r = lab.replay(self.log)
        self.assertEqual(
            (r["panels"], r["guest_checks"], r["priced"], r["orders"]), (24, 96, 64, 0)
        )
        self.assertEqual(r["eligible"], 8)
        self.assertEqual(
            r["first_eligible"],
            {
                "single": 8,
                "pair_item_price": 0,
                "pair_sale_only": 8,
                "pair_delivered": 8,
            },
        )
        self.assertEqual(
            r["selected_for_quote"],
            {
                "single": 8,
                "pair_item_price": 24,
                "pair_sale_only": 12,
                "pair_delivered": 8,
            },
        )
        self.assertEqual(
            r["discovery"],
            {
                "form_native": 9,
                "form_all": 20,
                "group_below_limit": 24,
                "group_low_sold_out": 20,
                "full_attributes": 20,
                "direct": 24,
                "sku_list": 20,
                "ambiguous": 4,
                "hybrid": 24,
                "fallback_calls": 4,
            },
        )

    def test_native_threshold_and_html_range(self):
        small = self.rows[30, "sale"]
        large = self.rows[31, "sale"]
        self.assertEqual(len(small["forms"]["native"]["rows"]), 30)
        self.assertFalse(large["forms"]["native"]["embedded"])
        self.assertEqual(len(large["forms"]["all"]["rows"]), 31)
        self.assertEqual(
            large["schemas"]["target"]["html"], large["schemas"]["parent"]["html"]
        )
        self.assertEqual(lab.resolve(large), ("V31-31", 100_000, True, "offer"))

    def test_hidden_is_distinct_from_unknown(self):
        row = self.rows[64, "hidden"]
        self.assertEqual(lab.resolve(row), ("V64-64", 100_000, False, "offer"))
        self.assertEqual([v["sku"] for v in row["api"]["pair"]["rows"]], ["V64-2"])
        self.assertIsNone(lab.choose(row))
        self.assertIsNone(lab.choose(row, pair=False))

    def test_overlap_requires_separate_id_permission(self):
        row = self.rows[30, "overlap"]
        self.assertIsNone(lab.resolve(row))
        self.assertIsNone(lab.resolve(row, allow_direct="yes"))
        self.assertEqual(
            lab.resolve(row, allow_direct=True), ("V30-30", 100_000, True, "direct")
        )
        row["api"]["target"]["rows"][0]["parent"] += 1
        with self.assertRaises(ValueError):
            lab.resolve(row, allow_direct=True)

    def test_conflicts_do_not_silently_downgrade(self):
        row = self.rows[4, "sale"]
        row["schemas"]["target"] = row["schemas"]["cheap"]
        with self.assertRaises(ValueError):
            lab.resolve(row, allow_direct=True)
        rows = row["api"]["pair"]["rows"]
        rows.append(rows[0])
        with self.assertRaises(ValueError):
            lab.choose(row)

    def test_ranking_has_no_access_to_quotes(self):
        before = self.rows[31, "sale"]
        after = self.rows[31, "after"]
        self.assertEqual(before["api"]["pair"], after["api"]["pair"])
        for row in (before, after):
            del row["quotes"]
            self.assertEqual(lab.choose(row, with_shipping=False), "V31-2")
        self.assertEqual(lab.choose(before), "V31-31")
        self.assertIsNone(lab.choose(after))

    def test_reject_reused_cart_or_mixed_snapshot(self):
        self.rows[4, "after"]["quotes"]["4"] = self.rows[4, "sale"]["quotes"]["4"]
        with self.assertRaises(ValueError):
            lab.replay(self.log)

    def test_reject_missing_panel_or_nonempty_order_log(self):
        self.log["orders"]["count"] = 1
        with self.assertRaises(ValueError):
            lab.replay(self.log)
        self.log["orders"]["count"] = 0
        self.log["panels"].pop()
        with self.assertRaises(ValueError):
            lab.replay(self.log)
