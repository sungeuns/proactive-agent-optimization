"""Replay the mixed catalog without WordPress, store credentials or a network."""

import shutil
import unittest

from optional import mixed_feed as lab
from tools import mixed_agent
from tools.sale_times import Invalid


class MixedFeed(unittest.TestCase):
    def setUp(self):
        self.data = lab.read()
        self.trial = self.data["trials"][0]
        self.before = self.trial["phases"]["before"]
        self.score = self.data["scores"][0]["before"]

    def test_file_rejection_and_row_holds_are_distinct(self):
        reports = [row for run in self.data["scores"] for row in run.values()]
        self.assertEqual(len(reports), 6)
        self.assertEqual(sum(len(row["timed"]) for row in reports), 50)
        self.assertEqual(sum(len(row["included"]) for row in reports), 14)
        self.assertEqual(
            {item for row in reports for item in row["visible"]},
            {"MIX-FLASH", "MIX-LATE", "MIX-OTHER"},
        )
        for row in reports:
            self.assertIsNone(row["all"])
            held = {x["number"]: x["code"] for x in row["held"]}
            self.assertEqual(
                {n: held[n] for n in row["timed"] if n in held},
                {
                    4: "saved",
                    8: "stock",
                    9: "stock",
                    10: "sku",
                    13: "variant",
                    14: "variant",
                },
            )
            self.assertEqual(row["legacy"], row["included"] + [11])
            self.assertEqual([held[11], held[12]], ["range"] * 2)
            self.assertEqual(row["oneReadCovers"], ["MIX-LATE"])

    def test_saved_sale_can_outlast_mapper_discount(self):
        after = self.trial["phases"]["after"]
        self.assertEqual(after["admin"], self.before["admin"])
        self.assertEqual(
            self.before["products"][4], self.trial["phases"]["during"]["products"][4]
        )
        self.assertNotIn("salePrice", after["products"][4]["productAttributes"])
        self.assertEqual(
            [
                phase["live"]["flash"]["price"]
                for phase in self.trial["phases"].values()
            ],
            ["120000", "97500", "120000"],
        )

    def test_one_budget_depends_on_local_interest_and_reserve(self):
        text, settings = lab.notice(self.before["at"], self.score["windows"])
        review = mixed_agent.review
        self.assertEqual(
            review(text, settings | {"budget": 3})["covered"], self.score["visible"]
        )
        self.assertEqual(
            review(text, settings | {"items": self.score["filtered"]})["covered"], []
        )
        flash = settings | {"items": ["MIX-FLASH"]}
        self.assertEqual(review(text, flash)["covered"], ["MIX-FLASH"])
        self.assertEqual(review(text, flash | {"reserve": 8})["covered"], [])
        self.assertEqual(review(text, flash | {"reserve": 7})["covered"], ["MIX-FLASH"])

    def test_reject_guest_access_and_crossed_boundary(self):
        for key, value in [
            ("orders", 1),
            ("guest", 200),
            ("done", self.trial["anchor"] + 9),
        ]:
            with self.subTest(key=key):
                original = self.before[key]
                self.before[key] = value
                with self.assertRaises(Invalid):
                    lab.validate(self.data)
                self.before[key] = original

    def test_check_against_woo_state_and_distinct_runs(self):
        self.score["windows"][0][1] += 1
        with self.assertRaises(Invalid):
            lab.validate(self.data)
        self.score["windows"][0][1] -= 1
        self.data["trials"][1] = self.trial
        with self.assertRaises(Invalid):
            lab.validate(self.data)

    @unittest.skipUnless(shutil.which("node"), "Local JavaScript replay")
    def test_full_mapper_rows_and_js_readers(self):
        self.assertEqual(lab.summarize(self.data["trials"]), self.data["scores"])

    @unittest.skipUnless(shutil.which("node"), "Local JavaScript replay")
    def test_one_incomplete_admin_row_loses_only_its_own_window(self):
        self.before["admin"] = [
            x for x in self.before["admin"] if x["sku"] != "MIX-LATE"
        ]
        score = lab.summarize([self.trial])[0]["before"]
        self.assertEqual(score["timed"], self.score["timed"])
        self.assertEqual(score["visible"], ["MIX-FLASH", "MIX-OTHER"])
