import json
import unittest
from copy import deepcopy

from optional import fresh_group as fg


class StoreVariationGroup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(fg.OUT.read_bytes())
        cls.report = fg.grade(cls.data)

    def test_projections(self):
        report = self.report
        self.assertEqual([x["n"] for x in report], [4, 31, 100, 101, 240])
        self.assertEqual([x["costs"]["all_rows"][0] for x in report], [1, 1, 1, 2, 3])
        self.assertEqual(sum(x["costs"]["all_ids"][0] for x in report), 476)
        for item in report:
            cost = item["costs"]
            self.assertEqual(item["n"], item["summary_mismatch"])
            self.assertLess(cost["all_rows"][1], cost["full"][1])
            self.assertLess(cost["all_rows"][2], cost["all_ids"][2])
            self.assertEqual(
                [cost[k][0] for k in ["pair", "pair_ids", "bound", "hidden_recover"]],
                [1, 2, 1, 2],
            )

    def test_request_and_query_totals(self):
        totals = {
            name: [
                sum(item["costs"][name][i] for item in self.report) for i in range(4)
            ]
            for name in self.report[0]["costs"]
        }
        self.assertEqual(totals["all_ids"], [476, 200217, 11905, 19992])
        self.assertEqual(totals["all_rows"], [8, 200701, 1633, 336])
        self.assertEqual(totals["full"], [8, 986371, 1633, 336])
        self.assertEqual(totals["pair"], [5, 4185, 155, 210])
        self.assertEqual(totals["pair_ids"], [10, 4170, 250, 420])

    def test_two_page_cuts(self):
        for case in self.data["groups"][-2:]:
            with self.subTest(count=case["size"]):
                before = case["before"]
                after = case["after"]
                later = case["changed"]
                mixed = before["price"]["rows"] + [
                    r for p in after["price"] for r in p["rows"]
                ]
                self.assertEqual(len(mixed), case["size"])
                self.assertNotIn(case["ids"][-1], {r[0] for r in mixed})
                self.assertEqual(len({r[0] for r in mixed}), len(mixed) - 1)
                mixed = after["group"][0]["rows"] + [
                    r for p in later["tail"] for r in p["rows"]
                ]
                self.assertEqual([r[0] for r in mixed], case["ids"])
                self.assertEqual(mixed[0][3], 135000)
                self.assertEqual(later["first"]["rows"][0][3], 100001)

    def test_overlap_boundaries_and_hidden_rows(self):
        for sample in self.data["groups"]:
            fresh = sample["after"]
            direct = [p["rows"][0] for p in fresh["direct"]]
            self.assertEqual(direct, [r for p in fresh["group"] for r in p["rows"]])
            self.assertEqual([direct[1], direct[-1]], fresh["subset"]["rows"])
            self.assertEqual(
                [direct[1], direct[2], direct[-1]], fresh["bound"][0]["rows"]
            )
            self.assertEqual([direct[1]], sample["hidden"]["pair"]["rows"])
            hidden = sample["hidden"]["direct"]["rows"][0]
            self.assertEqual(hidden[:4], direct[-1][:4])
            self.assertFalse(hidden[4])
            self.assertTrue(hidden[5])
            self.assertEqual(sample["hidden"]["quote"]["status"], "unavailable")

    def test_mixed_versions(self):
        for case in self.report[-2:]:
            n = case["n"]
            self.assertEqual(case["price_pages"]["missing"], [f"V{n}-{n}"])
            self.assertEqual(len(case["price_pages"]["duplicate"]), 1)
            self.assertEqual(
                case["id_pages"], {"missing": [], "duplicate": [], "stale": [f"V{n}-1"]}
            )

    def test_sku_mapping_and_approval_drift(self):
        for fields, value in [
            (("after", "group", 0, "rows", 0, 1), 0),
            (("after", "subset", "rows", 1, 2), "V4-1"),
            (("after", "direct", 0, "rows", 0, 4), 1),
            (("after", "pair", "rows", 0, 6), True),
            (("after", "bound", 0, "total"), 100),
            (("after", "control", 1, "total"), 99999),
            (("before", "price", "pages"), 1),
            (("hidden", "direct", "rows", 0, 4), True),
            (("changed", "group", 0, "rows", 0, 3), 135000),
            (("after", "group", 1, "queries"), 0),
        ]:
            with self.subTest(fields=fields):
                sample = deepcopy(self.data["groups"][-1])
                obj = sample
                for k in fields[:-1]:
                    obj = obj[k]
                obj[fields[-1]] = value
                with self.assertRaises(ValueError):
                    fg.audit(sample)

    def test_incomplete_or_changed_sample(self):
        for field, value in [
            ("groups", self.data["groups"][:-1]),
            ("orders", {"count": 1}),
        ]:
            with self.assertRaises(ValueError):
                fg.grade(self.data | {field: value})
        changed = deepcopy(self.data)
        changed["groups"][0]["after"]["full"][0]["bytes"] += 1
        with self.assertRaises(ValueError):
            fg.reproduce(changed, self.data)
