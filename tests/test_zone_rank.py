"""Test decision-only replay, separating first-choice utility from any success."""

import json
import unittest
from copy import deepcopy
from itertools import permutations

from optional import zone_rank as rank
from tools.sale_times import Invalid


def capture():
    return json.loads(rank.SOURCE.read_bytes())


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = capture()
        cls.cases = rank.read_stores(cls.data)
        cls.result = rank.calculate()

    def test_publish_and_repeat_have_to_agree(self):
        doc = deepcopy(self.data)
        scene = doc["stores"][1]["cases"]["free"]
        scene["docs"]["html"] = scene["docs"]["html"].replace(
            "63122 6000 97000", "63122 6000 97001"
        )
        with self.assertRaises(Invalid):
            rank.read_stores(doc)
        for field in ("total", "fee"):
            scene = deepcopy(self.data["stores"][0]["cases"]["same"])
            scene["truth"]["04524"][0][2 if field == "total" else 3] = "1"
            with self.assertRaises(Invalid):
                rank.read_case(scene, "04524")

    def test_fixed_order_archive_and_equal_weight(self):
        self.assertEqual(rank.digest(rank.OUT), rank.PIN)
        self.assertEqual(json.loads(rank.OUT.read_bytes()), self.result)
        self.assertEqual(len(self.cases), 16)
        self.assertEqual(self.result["orders"], 120)
        self.assertEqual(self.result["fixedTop"]["prefer"], 8)
        self.assertEqual(self.result["fixedTop"]["json"], 12)
        both = self.result["panels"]["both"]
        for method, counts in self.result["topPerOrder"].items():
            self.assertEqual(sum(counts.values()), 120)
            self.assertEqual(
                sum(int(k) * v for k, v in counts.items()), both[method]["top"]
            )

    def test_each_captured_permutation_against_simple_masks(self):
        # Derive admissible sets directly from the recorded controls, without
        # consulting projections or the scoring code under test.
        for name, scene in self.data["stores"][0]["cases"].items():
            for code, rows in scene["truth"].items():
                case = self.cases[name, code]
                valid = {
                    item
                    for item, unit, total, fee in rows
                    if int(unit) <= 98000 and int(total) <= 101000 and int(fee) <= 6000
                }
                prices = {item: int(unit) for item, unit, _, _ in rows}
                for order in permutations(prices):
                    first = next((s for s in order if s in valid), None)
                    for method in ("all", "stop5", "fresh"):
                        self.assertEqual(rank.choose(case, order, method)[1], first)
                    for k in range(1, 6):
                        checked, chosen = rank.choose(case, order, f"stop{k}")
                        expect = next((s for s in order[:k] if s in valid), None)
                        self.assertEqual(chosen, expect)
                        n = order.index(expect) + 1 if expect else k
                        self.assertEqual(checked, list(order[:n]))
                    cheapest = min(order, key=prices.get)
                    self.assertEqual(
                        rank.choose(case, order, "cheap"),
                        ([cheapest], cheapest if cheapest in valid else None),
                    )
                    self.assertEqual(
                        rank.choose(case, order, "json"),
                        rank.choose(case, order, "html"),
                    )

    def test_free_shipping_starts_at_equality_and_exception_wins(self):
        scene = self.cases["free", "63122"]
        self.assertEqual(scene.projections["html"]["A0"], (97000, 0))
        self.assertEqual(scene.projections["html"]["A1"], (102000, 6000))
        self.assertEqual(rank.choose(scene, rank.ORDER, "flat"), (["A2"], "A2"))
        self.assertEqual(rank.choose(scene, rank.ORDER, "html"), (["A4"], "A4"))

    def test_late_decrease_can_leave_a_lower_ranked_quote(self):
        scene = self.cases["down", "63122"]
        row = rank.score(scene, rank.ORDER, "json")
        self.assertEqual((row["lower"], row["estimateHigh"], row["checks"]), (1, 1, 1))
        self.assertEqual(rank.choose(scene, rank.ORDER, "retry"), (["A2", "A4"], "A4"))
        self.assertEqual(rank.choose(scene, rank.ORDER, "fresh"), (["A4"], "A4"))

    def test_late_increase_can_leave_no_quote(self):
        scene = self.cases["up", "63122"]
        row = rank.score(scene, rank.ORDER, "json")
        self.assertEqual((row["miss"], row["estimateLow"], row["checks"]), (1, 1, 1))
        self.assertEqual(rank.choose(scene, rank.ORDER, "retry"), (["A4", "A2"], "A2"))

    def test_cheap_overlapping_rate_and_real_silence_differ(self):
        scene = self.cases["excluded", "63122"]
        self.assertEqual(rank.choose(scene, rank.ORDER, "pooled"), (["A4"], None))
        self.assertEqual(rank.choose(scene, rank.ORDER, "json"), ([], None))
        all_five = rank.score(scene, rank.ORDER, "stop5")
        self.assertEqual(
            (all_five["emptyChecks"], all_five["silent"], all_five["miss"]), (5, 1, 0)
        )

    def test_retry_cannot_find_an_unchecked_change_or_an_unchanged_first_cart(self):
        self.assertEqual(
            self.result["postHocCross"]["topJsonThenRetryThenEligible"][
                "excluded-same"
            ],
            [0, 0, 120],
        )
        self.assertEqual(
            self.result["postHocCross"]["topJsonThenRetryThenEligible"]["high-free"],
            [30, 30, 120],
        )
        scene = self.cases["high", "63122"]
        # The first item still costs 101,000. A more preferred SKU has become
        # free to ship, but the first quote contains no evidence of the change.
        changed = scene._replace(control=self.cases["free", "63122"].control)
        self.assertEqual(rank.choose(changed, rank.ORDER, "retry"), (["A2"], "A2"))
        self.assertEqual(rank.valid_order(changed, rank.ORDER)[0], "A4")

    def test_totals_caps_and_no_double_counting(self):
        panels = self.result["panels"]
        for name, methods in panels.items():
            self.assertEqual(methods["prefer"], methods["stop1"])
            self.assertEqual(methods["html"], methods["json"])
            for method, v in methods.items():
                self.assertEqual(v["eligible"], v["top"] + v["lower"] + v["miss"])
                self.assertEqual(v["eligible"] + v["silent"], v["requests"])
                budget = rank.SEQUENTIAL.get(
                    method,
                    5 if method == "all" else 2 if method in ("rescue", "retry") else 1,
                )
                self.assertLessEqual(
                    v["checks"], (v["requests"] - v["noCheck"]) * budget
                )
                self.assertLessEqual(v["emptyChecks"], v["silent"] * budget)
                if name == "both":
                    self.assertEqual((v["requests"], v["eligible"]), (1920, 1680))
                    for metric, count in v.items():
                        self.assertEqual(
                            count,
                            sum(panels[code][method][metric] for code in rank.CODES),
                        )
                if name == "63122":
                    for metric, count in v.items():
                        self.assertEqual(
                            count,
                            sum(
                                panels[p][method][metric]
                                for p in (
                                    "exceptionStable",
                                    "exceptionDown",
                                    "exceptionUp",
                                )
                            ),
                        )

    def test_cart_bounds_and_rank_input(self):
        self.assertTrue(rank.allowed(95000, (101000, 6000)))
        self.assertFalse(rank.allowed(94000, (100001, 6001)))
        self.assertFalse(rank.allowed(98000, (101001, 3001)))
        self.assertFalse(rank.allowed(98001, (98001, 0)))
        self.assertFalse(rank.allowed(97000, (97000, 1)))
        case = self.cases["same", "04524"]
        for order in [rank.ORDER[:4], ("A0",) * 5, (*rank.ORDER[:4], "A9")]:
            with self.assertRaises(Invalid):
                rank.choose(case, order, "json")
