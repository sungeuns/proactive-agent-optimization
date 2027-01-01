"""Fresh guest totals and seller write signals on the RateShift fixture."""

import unittest
from copy import deepcopy
from itertools import combinations

from optional import catch_renew_rateshift_hooks as lab


class HookTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.read()
        cls.results = lab.validate(cls.data)
        cls.rows = cls.data["runs"][0]["rows"]
        cls.by_step = {row["step"]: row for row in cls.rows}

    def test_two_matching_stores(self):
        self.assertEqual(
            sum(len(row["carts"]) for run in self.data["runs"] for row in run["rows"]),
            464,
        )
        self.assertTrue(all(row["rules"]["orders"] == 0 for row in self.rows))
        self.assertEqual(self.by_step["denied"]["status"], 401)
        for step in ("denied", "read"):
            self.assertEqual(self.by_step[step]["events"], [])

    def test_equal_unit_prices_threshold(self):
        before = self.by_step["read"]["carts"]
        after = self.by_step["threshold"]["carts"]
        self.assertEqual([r[0] for r in before], [r[0] for r in after])
        self.assertEqual(
            [a[-1] - b[-1] for a, b in zip(after, before, strict=True)],
            [0, -4000, -4000, 0, 0, 0, 0, 0],
        )
        self.assertEqual(
            self.by_step["threshold"]["events"], ["restMethodWrite", "updated_option"]
        )

    def test_three_distinct_changes_to_method_order(self):
        for step, expected in (
            ("restFree", ["restMethodWrite"]),
            ("ajaxFree", ["orderHint", "zoneSaved"]),
            ("helperPaid", []),
        ):
            self.assertEqual(self.by_step[step]["events"], expected)
        self.assertEqual(self.by_step["ajaxFree"]["carts"][2][-1], 95000)
        self.assertEqual(self.by_step["helperPaid"]["carts"][2][-1], 99000)

    def test_detection_ladder(self):
        for family, hits, extra in (
            ("product", 1, 1),
            ("plusOptions", 9, 2),
            ("plusZone", 15, 3),
            ("plusREST", 16, 5),
            ("compareAfterSignal", 16, 0),
            ("compareEveryStep", 17, 0),
        ):
            score = self.results[family]
            self.assertEqual(
                (score["hits"], len(score["extra"]), len(score["misses"])),
                (hits, extra, 21 - hits),
            )
        self.assertEqual(
            self.results["plusREST"]["extra"],
            ["repeat", "title", "restNoop", "zoneRename", "unitTitle"],
        )
        self.assertEqual(
            self.results["compareAfterSignal"]["misses"],
            ["helperPaid", "extra", "removeExtra", "localized", "removeLocal"],
        )

    def test_one_cart_depends_on_where_it_is_checked(self):
        early = lab.analyze(self.rows[:-2])
        self.assertEqual(early["04524C"]["hits"], 19)
        self.assertEqual(self.results["04524C"]["misses"], ["localized", "removeLocal"])
        self.assertEqual(self.results["63122B"]["misses"], ["helperPaid"])
        options = [self.results[code + sku]["misses"] for code, sku in lab.CASES]
        self.assertEqual(min(map(len, options)), 1)
        self.assertEqual(
            sum(
                not set(left).intersection(right)
                for left, right in combinations(options, 2)
            ),
            2,
        )

    def test_equal_total_different_components(self):
        start = self.by_step["base"]
        end = deepcopy(start)
        end["step"] = "sameTotal"
        end["events"] = ["updated_option"]
        end["carts"][0][1] -= 1
        end["carts"][0][2] += 1
        comparison = lab.analyze([start, end])
        self.assertEqual(comparison["plusOptions"]["extra"], ["sameTotal"])
        self.assertEqual(comparison["04524A"]["wakes"], 0)

    def test_unseen_rise_hides_a_real_repeat(self):
        self.assertEqual(lab.crossings(self.rows, "product")["hits"], [])
        self.assertEqual(lab.crossings(self.rows, "product")["late"], ["unit"])
        self.assertEqual(len(lab.crossings(self.rows, "every")["hits"]), 7)
        signals = lab.crossings(self.rows, "signals")
        self.assertEqual(signals["misses"], ["hide", "removeExtra"])
        self.assertEqual(len(signals["hits"]), 5)
        self.assertFalse(signals["late"])
        self.assertTrue(self.by_step["hide"]["events"])
        self.assertFalse(self.by_step["helperPaid"]["events"])

    def test_reject_altered_evidence(self):
        for part in (
            "versions",
            "rules",
            "status",
            "carts",
            "events",
            "sources",
            "probeOrder",
        ):
            data = deepcopy(self.data)
            run = data["runs"][0]
            row = run["rows"][3]
            if part == "versions":
                run["versions"]["wordpress"] = "unmeasured"
            elif part == "rules":
                row["rules"]["hide"] = False
            elif part == "status":
                row["status"] = 202
            elif part == "carts":
                for sample in data["runs"]:
                    sample["rows"][3]["carts"][1][-1] += 1
            elif part == "events":
                row["events"] = []
            elif part == "sources":
                data["sources"]["measurementCode"] = "changed"
            else:
                data["probes"].reverse()
            with self.subTest(part=part), self.assertRaises(ValueError):
                lab.validate(data)


if __name__ == "__main__":
    unittest.main()
