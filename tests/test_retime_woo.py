"""Replay the private Woo manager-save experiment from reduced observations."""

import json
import unittest
from copy import deepcopy

from optional import retime_woo as lab
from tools.sale_times import Invalid, unique


class RetimeSave(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes(), object_pairs_hook=unique)
        self.rows = self.data["shops"][0]["records"]

    def test_counts_and_signals_follow_persisted_state(self):
        report = lab.grade(self.data)
        self.assertEqual(
            report["counts"],
            {
                "saves": 108,
                "announcements": 20,
                "guest_reads": 8,
                "denied": 4,
                "exceptions": 2,
            },
        )
        self.assertEqual(
            report["announcements_by_path"],
            {"rest": 4, "guest": 0, "burst": 6, "crud": 8, "box": 2},
        )
        for shop in self.data["shops"]:
            rows = shop["records"]
            notice = rows["earlier"]["signals"][0]
            self.assertEqual(notice["previous"], rows["announced"]["hint"]["check_at"])
            self.assertEqual(notice["check_at"], rows["seen"]["hint"]["check_at"])
            self.assertEqual(
                rows["earlier"]["marks"][-1], ["earlier", notice["check_at"]]
            )
            self.assertEqual(len(rows["repeat"]["signals"]), 3)
            self.assertEqual(rows["earlier_again"]["actor"], "admin")

    def test_date_fields_vs_seconds(self):
        for shop in self.data["shops"]:
            r = shop["records"]
            self.assertEqual(
                r["earlier_again"]["before"]["start"]
                - r["earlier_again"]["after"]["start"],
                100,
            )
            self.assertNotEqual(
                r["earlier_again"]["before"]["end"], r["earlier_again"]["after"]["end"]
            )
            notice = r["admin_advance"]["signals"][0]
            self.assertEqual(notice["previous"] - notice["check_at"], 2 * 86400)
            self.assertEqual(r["admin_seen"]["hint"], {"check_at": notice["check_at"]})
            self.assertEqual(r["missing_end"]["after"]["end"], 0)
            self.assertEqual(r["missing_end"]["signals"], [])
            self.assertGreater(r["null_end"]["after"]["end"], 0)
            self.assertEqual(len(r["null_end"]["signals"]), 1)

    def test_no_private_or_unapproved_changes(self):
        for key in (
            "production",
            "protected",
            "closed",
            "private",
            "hide",
            "rename",
            "zero",
            "out",
            "unlisted",
            "different",
            "noagenda",
            "noopt",
            "guest_save",
            "author_save",
            "lost_manager",
            "late_edit",
        ):
            r = self.rows[key]
            with self.subTest(case=key):
                self.assertLess(r["after"]["start"], r["before"]["start"])
                self.assertEqual(r["signals"], [])
        for key in (
            "initial",
            "new_plan",
            "price_only",
            "end_only",
            "later",
            "clear",
            "live_now",
            "restore",
            "admin_save",
            "same",
            "changed_at_start",
            "admin_repeat",
        ):
            self.assertEqual(self.rows[key]["signals"], [])
        self.assertEqual(self.rows["denied_guest"]["status"], 401)
        self.assertEqual(self.rows["denied_author"]["status"], 403)

    def test_known_observer_failure_limitation(self):
        row = self.rows["listener_failed"]
        self.assertEqual(row["signals"][0]["check_at"], row["after"]["start"])
        self.assertEqual(row["open_hook"], "woocommerce_after_product_object_save")

    def test_no_observed_extra_store_writes(self):
        for shop in self.data["shops"]:
            for key in ("advance_baseline", "advance_both"):
                row = shop["records"][key]
                self.assertEqual((row["writes"], row["jobs"]), (13, 2))
            for row in shop["records"].values():
                self.assertEqual(
                    (
                        row["observer_writes"],
                        row["observer_jobs"],
                        row["mail"],
                        row["http"],
                    ),
                    (0, 0, 0, 0),
                )

    def test_verifier_refuses_wrong_notice_or_wrong_save(self):
        for fault in (
            "amount",
            "unknown",
            "same",
            "extra",
            "missing",
            "order",
            "timestamp",
            "guest",
            "changed",
            "job",
            "hash",
        ):
            data = deepcopy(self.data)
            rows = data["shops"][0]["records"]
            signal = rows["earlier"]["signals"][0]
            if fault == "amount":
                signal["price"] = 97500
            elif fault == "unknown":
                signal["product"] = 10
            elif fault == "same":
                signal["previous"] = signal["check_at"]
            elif fault == "extra":
                rows["same"]["signals"].append(signal)
            elif fault == "missing":
                rows["repeat"]["signals"].pop()
            elif fault == "order":
                rows["earlier"]["marks"].reverse()
            elif fault == "timestamp":
                signal["read"] = signal["check_at"]
            elif fault == "guest":
                rows["seen"]["hint"]["previous"] = signal["previous"]
            elif fault == "changed":
                rows["earlier"]["after"]["start"] += 1
            elif fault == "job":
                rows["advance_both"]["observer_jobs"] = 1
            elif fault == "hash":
                data["plugin_sha256"] = "0" * 64
            with self.subTest(fault=fault), self.assertRaises(Invalid):
                lab.grade(data)


if __name__ == "__main__":
    unittest.main()
