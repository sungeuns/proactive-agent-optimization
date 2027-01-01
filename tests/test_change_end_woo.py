"""Regrade observed cutoffs, guest quotes and public/native timing independently."""

import json
import unittest
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo

from optional.woo.change_end import (
    AUDIT,
    OUT,
    PHASES,
    SHIFTS,
    SKUS,
    ZONES,
    active,
    audit,
    epoch,
    score,
    stamp,
    summarize,
)


class EndChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = [json.loads(path.read_bytes()) for path in (OUT, AUDIT)]

    def test_complete_measured_pair(self):
        for run in self.runs:
            summary = summarize(run["stores"])
            if "prices" in run["summary"]:
                summary["prices"] = audit(run["stores"])
            self.assertEqual(summary, run["summary"])
            self.assertEqual(summary["guest_carts"], 90)
            self.assertEqual(summary["time_only_edits"], 6)
            self.assertEqual(summary["changed_prop_names_end"], 6)
            self.assertEqual(summary["save_hook_matches_seller"], 6)
            self.assertEqual(
                summary["end_seen"],
                {"ld": 6, "html": 0, "store": 0, "rss2": 0, "atom": 0},
            )
            self.assertEqual(
                summary["body_changed"],
                {"ld": 6, "html": 0, "store": 0, "rss2": 0, "atom": 6},
            )
            for zone, store in run["stores"].items():
                self.assertEqual(store["orders"], 0)
                self.assertEqual(store["versions"]["timezone"], zone)
                self.assertEqual(set(store["stages"]), set(PHASES))
        self.assertEqual(
            len({s["old"] for run in self.runs for s in run["stores"].values()}), 4
        )

    def test_hook_and_job_identity(self):
        for run in self.runs:
            for store in run["stores"].values():
                old = store["old"]
                corrected = store["stages"]["corrected"]
                hooks = corrected["hooks"]
                self.assertEqual(set(hooks["update_product"]), set(SKUS))
                for sku, offset in SHIFTS.items():
                    row = corrected["items"][sku]
                    self.assertEqual(hooks["update_product"][sku], [row["stored"]])
                    self.assertEqual(
                        row["scheduled"], [] if offset is None else [old + offset]
                    )
                    if offset:
                        self.assertEqual(
                            hooks["updated_props"][sku], [["date_on_sale_to"]]
                        )
                        self.assertEqual(row["changed"], ["ld", "atom"])
                        self.assertEqual(row["end_seen"], ["ld"])
                        self.assertEqual(
                            row["ld_day"],
                            store["stages"]["initial"]["items"][sku]["ld_day"],
                        )
                self.assertEqual(hooks["updated_props"]["END-KEEP"], [[]])
                self.assertEqual(corrected["items"]["END-KEEP"]["changed"], ["atom"])
                self.assertEqual(
                    corrected["items"]["END-CANCEL"]["ld_bounds"], [None, None]
                )

    def test_cart_and_offer_match_in_clock_window(self):
        for run in self.runs:
            for zone, store in run["stores"].items():
                for phase, stage in store["stages"].items():
                    observed = store["old"] + stage["completed_ms"] // 1000
                    for sku, row in stage["items"].items():
                        begin, end = row["stored"]
                        current = begin is not None and epoch(
                            begin
                        ) <= observed < epoch(end)
                        price = (
                            (120000 if sku == "END-HIGH" else 100000)
                            if current
                            else 150000
                        )
                        self.assertIs(row["store_on_sale"], current)
                        self.assertEqual(row["store_price"], price)
                        self.assertEqual(row["ld_price"], price)
                        self.assertEqual(
                            row["html_prices"], [150000, price] if current else [150000]
                        )
                        self.assertEqual(row["cart_krw"], price - 10000)
                        bounds = (
                            [
                                datetime.fromtimestamp(
                                    epoch(t), ZoneInfo(zone)
                                ).isoformat()
                                for t in (begin, end)
                            ]
                            if current
                            else [None, None]
                        )
                        self.assertEqual(row["ld_bounds"], bounds)
                        if phase == "next_campaign" and sku == "END-EXTEND":
                            self.assertGreater(epoch(begin), store["old"] + 15)
                            self.assertTrue(current)

    def test_frozen_end_misses_extension_and_new_campaign(self):
        for run in self.runs:
            for store in run["stores"].values():
                rows = score(store)
                for strategy in (
                    "basket_only",
                    "store_flag_and_basket",
                    "fresh_ld_and_basket",
                ):
                    self.assertTrue(all(r[strategy] == r["valid"] for r in rows))
                missed = [
                    (r["sku"], r["phase"])
                    for r in rows
                    if r["valid"] and not r["initial_end_and_basket"]
                ]
                self.assertEqual(
                    missed,
                    [
                        ("END-EXTEND", phase)
                        for phase in (
                            "old_before_tick",
                            "old_after_tick",
                            "next_campaign",
                        )
                    ],
                )
                self.assertFalse(
                    any(r["valid"] for r in rows if r["sku"] == "END-HIGH")
                )

    def test_reject_incomplete_or_contaminated_measurements(self):
        stores = self.runs[0]["stores"]
        with self.assertRaises(ValueError):
            summarize({ZONES[0]: stores[ZONES[0]]})
        for mutation in ("clock", "sku", "same_id", "wrong_cutoff", "orders"):
            bad = deepcopy(stores["UTC"])
            stage = bad["stages"]["corrected"]
            if mutation == "clock":
                stage["completed_ms"] = -15000
            elif mutation == "sku":
                del stage["items"]["END-CANCEL"]
            elif mutation == "same_id":
                bad["stages"]["next_campaign"]["items"]["END-EXTEND"]["id"] += 1
            elif mutation == "wrong_cutoff":
                stage["items"]["END-SHORTEN"]["stored"][1] = stamp(bad["old"])
            else:
                bad["orders"] = 1
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                score(bad)

    def test_no_ungrounded_datetime(self):
        with self.assertRaises(ValueError):
            epoch("2026-12-25T10:30:00")
        self.assertFalse(active([None, None], 1))
        self.assertFalse(active([stamp(1), stamp(2)], 2))
