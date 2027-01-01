"""Offline scoring checks for the pinned isolated four-display experiment."""

import unittest

from optional import lantern_latch_pulse_spare_screen as study


def scenario(doc, case):
    return next(row["steps"][-1] for row in doc["cases"] if row["case"] == case)


class SpareScreenTest(unittest.TestCase):
    def test_paired_episode_counts_and_pixel_bounds(self):
        data = study.read()
        report = study.grade(data)
        self.assertEqual(data["before"], data["after"])
        self.assertEqual(data["after"]["orders"], 0)
        self.assertEqual(
            (report["states"], report["carts"], report["calls"]), (34, 36, 26)
        )
        self.assertLessEqual(report["max_gap"], 100)
        self.assertGreaterEqual(report["duration"][0], 420)
        self.assertEqual(report["unknown"], 0)
        for policy, single, silent, duplicate in (
            ("primary", 9, 4, 0),
            ("independent", 3, 2, 8),
            ("shared", 10, 3, 0),
        ):
            row = report["arms"][policy]
            self.assertEqual(
                (row["eligible"], row["controls"], row["silent"]), (13, 23, 23)
            )
            self.assertEqual(
                (row["single"], row["zero"], row["duplicates"]),
                (single, silent, duplicate),
            )
            for key in ("wrong", "late", "short", "unwanted", "unrequested"):
                self.assertEqual(row[key], 0)
        cases = report["cases"]
        for case in ("late_a", "race", "both"):
            self.assertEqual(cases[case]["independent"]["duplicates"], 1)
            self.assertEqual(cases[case]["shared"]["single"], 1)
        for case in ("two_items", "reentry"):
            self.assertEqual(cases[case]["shared"]["single"], 2)
        self.assertEqual(cases["spare"]["primary"]["missed"], 1)
        self.assertEqual(cases["spare"]["shared"]["single"], 1)

    def test_uncertain_claims_classified_by_screen_only(self):
        doc = study.read()
        for case in ("ack_lost", "before_display"):
            self.assertEqual(
                scenario(doc, case)["claims"]["shared"]["SKU0000"][-1], "uncertain"
            )
        cases = study.grade(doc)["cases"]
        self.assertEqual(cases["ack_lost"]["shared"]["single"], 1)
        self.assertEqual(cases["before_display"]["shared"]["zero"], 1)
        self.assertEqual(cases["before_display"]["independent"]["single"], 1)
        for sample in scenario(doc, "ack_lost")["screens"]["shared_a"]["samples"]:
            sample[1] = "blank"
        edited = study.grade(doc)["cases"]["ack_lost"]["shared"]
        self.assertEqual((edited["single"], edited["zero"]), (0, 1))

    def test_inconsistent_claim_or_replay_cannot_pass(self):
        doc = study.read()
        scenario(doc, "reentry")["claims"]["shared"]["SKU0000"][2] = 2
        with self.assertRaises(ValueError):
            study.grade(doc)
        doc = study.read()
        lane = scenario(doc, "late_a")["screens"]["shared_a"]
        lane["retry"][1]["cards"] = [["SKU0000", 99000, 2]]
        with self.assertRaises(ValueError):
            study.grade(doc)

    def test_cart_and_race_evidence_required(self):
        doc = study.read()
        scenario(doc, "primary")["carts"]["SKU0000"][1]["total"] += 1
        with self.assertRaises(ValueError):
            study.grade(doc)
        doc = study.read()
        screens = scenario(doc, "race")["screens"]
        screens["shared_a"]["first"][0] = screens["shared_b"]["first"][2] + 1
        with self.assertRaises(ValueError):
            study.grade(doc)
