import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_firstpage as run


class FirstPageBrowser(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(run.capture.OUT.read_bytes())
        self.rows = self.doc["rows"]

    def test_replay_both_settings(self):
        report = run.frozen()
        for setup, on_time, upper in (
            ("concurrent", [22, 21, 7, 14, 22], [6, 8, 0, 2, 8]),
            ("single", [24, 24, 8, 14, 24], [8, 9, 0, 2, 8]),
        ):
            data = report[setup]
            self.assertEqual(data["eligible"], 24)
            self.assertEqual(data["trials"], 150)
            self.assertEqual(data["updates"], 3030)
            self.assertEqual(
                data["traffic_all"],
                {"gets": 312, "carts": 124, "displayed": 104, "bytes": 119658},
            )
            self.assertEqual(data["wait_alone_at_or_over_limit"], 12)
            self.assertEqual([data["arms"][k]["on_time"] for k in run.ARMS], on_time)
            self.assertEqual([data["arms"][k]["save_upper"] for k in run.ARMS], upper)
            self.assertEqual(data["arms"]["first"]["missing"], 16)
            self.assertEqual(data["paired_on_time"]["drain_compact"]["drain_only"], 0)
            self.assertEqual(data["controls"]["off"]["gets"], 0)
            self.assertEqual(sum(x["displayed"] for x in data["controls"].values()), 0)
            for arm in data["arms"].values():
                self.assertEqual(arm["on_time"] + arm["late"] + arm["missing"], 24)
                self.assertEqual(arm["deadline_hits"]["350"], arm["on_time"])
                self.assertLessEqual(arm["save_upper"], arm["on_time"])

    def test_deadline_excludes_equality(self):
        example = next(r for r in self.rows if r["arms"]["json"]["ms"] == 350)
        self.assertFalse(run.hit(example, "json"))
        self.assertTrue(run.hit(example, "json", 351))
        edge = 350 + run.delay(example)
        self.assertFalse(run.hit(example, "json", edge, from_save=True))
        self.assertTrue(run.hit(example, "json", edge + 1, from_save=True))

    def test_page_at_101_and_forged_bytes(self):
        row = next(r for r in self.rows if r["rank"] == 101)
        arm = row["arms"]["drain"]
        self.assertEqual(arm["pages"], 6)
        self.assertEqual(arm["trace"][-2][0], "page/100")
        arm["bytes"] += 1
        arm["trace"][-2][1] += 1
        with self.assertRaises(ValueError):
            run.check_arm(row, "drain")

    def test_skip_page_and_fake_first_hit(self):
        row = next(r for r in self.rows if r["rank"] == 21)
        row["arms"]["drain"]["trace"][1][0] = "page/40"
        row["arms"]["first"]["ms"] = 1
        for k in ("drain", "first"):
            with self.assertRaises(ValueError):
                run.check_arm(row, k)

    def test_no_unconsented_request_or_overpriced_card(self):
        for state in ("off", "fee", "stock"):
            row = next(r for r in self.rows if r["state"] == state)
            row["arms"]["json"]["ms"] = 349
            with self.assertRaises(ValueError):
                run.check_arm(row, "json")

    def test_cart_truth(self):
        for field, change in (
            ("amount", 109999),
            ("status", 400),
            ("currency", "USD"),
            ("sku", "OW-X"),
            ("units", True),
        ):
            row = deepcopy(self.rows[0])
            row["arms"]["html"]["quote"][field] = change
            with self.assertRaises(ValueError):
                run.check_arm(row, "html")

    def test_wrong_text_and_too_early_frame(self):
        first = self.rows[0]["arms"]
        first["html"]["text"] = "html · OW-D · 1개 · 105,000원"
        first["json"]["ms"] = first["json"]["trace"][-1][2] - 1
        for k in ("html", "json"):
            with self.assertRaises(ValueError):
                run.check_arm(self.rows[0], k)

    def test_bad_batch_or_order(self):
        for change in ("saved", "price", "fee", "html", "order"):
            doc = deepcopy(self.doc)
            row = doc["rows"][0]
            if change == "order":
                row["order"].reverse()
            else:
                row["batch"][change] = 0
            with self.assertRaises(ValueError):
                run.summary(doc)

    def test_missing_trial_and_source_drift(self):
        doc = deepcopy(self.doc)
        doc["rows"].pop()
        self.doc["sources"].popitem()
        for changed in (doc, self.doc):
            with self.assertRaises(ValueError):
                run.summary(changed)
        for path in run.PINS:
            with patch.dict(run.PINS, {path: "e" * 64}), self.assertRaises(ValueError):
                run.frozen()


if __name__ == "__main__":
    unittest.main()
