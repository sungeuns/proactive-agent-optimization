"""Validate the held-out seller program and every independently resumed cart family."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_firstplan_store as study

rules = study.rules


class FirstPlanStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shops = json.loads(study.RAW.read_bytes())
        cls.shop = cls.shops[0]
        cls.frames = cls.shop["frames"]
        cls.summary = study.frozen()

    def test_pins(self):
        self.assertIn(str(study.RAW.relative_to(study.ROOT)), study.PINS)
        for key in study.PINS:
            with (
                self.subTest(key=key),
                patch.dict(study.PINS, {key: "f" * 64}),
                self.assertRaises(ValueError),
            ):
                study.replay()

    def test_opportunity_and_limits(self):
        for shop in self.shops:
            self.assertEqual(
                [len(study.transitions(shop, i)) for i in range(1, 10)],
                [7, 0, 0, 11, 8, 0, 0, 12, 0],
            )
        self.assertEqual(self.summary["observations"]["pairs"], 432)
        self.assertEqual(self.summary["observations"]["public"], 40)
        self.assertEqual(self.summary["independent"]["6"]["ceiling"], 48)
        self.assertEqual(self.summary["independent"]["6"]["live"]["matched"], 40)
        self.assertEqual(self.summary["independent"]["36"]["live"]["matched"], 76)
        self.assertEqual(self.summary["independent"]["36"]["order"]["matched"], 76)
        for budget, rows in self.summary["independent"].items():
            for k in (*rules.TRIAL, *rules.CONTROLS, "adaptive"):
                with self.subTest(budget=budget, k=k):
                    self.assertLessEqual(rows[k]["matched"], rows["ceiling"])
                    self.assertLessEqual(rows[k]["calls"], 18 * int(budget))
                    self.assertEqual(rows[k]["opportunities"], 76)
                    self.assertEqual(rows[k]["wrong"], 0)

    def test_wrong_board_ignored_until_next_release(self):
        old = self.frames[1]["public"]
        new = self.frames[2]["public"]
        self.assertEqual(old["terms"], new["terms"])
        self.assertEqual(old["announced"], [2, 68100, 4800])
        self.assertNotEqual(old["announced"][1:], new["terms"][:2])
        signal = self.frames[4]["public"]
        unplanned = self.frames[5]["public"]
        self.assertEqual(signal["announced"][1:], signal["terms"][:2])
        self.assertNotEqual(signal["announced"][1:], unplanned["terms"][:2])
        self.assertEqual(
            self.summary["actual"]["plan"]["phase"]["cancel"]["immediate"], 0
        )
        self.assertGreater(self.summary["actual"]["plan"]["phase"]["cancel"]["cart"], 0)
        self.assertEqual(study.replay_single(self.shop, 5, "plan", 6)["matched"], 0)
        self.assertEqual(study.replay_single(self.shop, 5, "live", 6)["matched"], 5)

    def test_expiry_requires_retry(self):
        early = self.frames[6]["after"]
        late = self.frames[7]["public"]
        self.assertEqual(early["terms"], late["terms"])
        self.assertLessEqual(early["at"], early["terms"][-1])
        self.assertGreater(late["at"], late["terms"][-1])
        self.assertEqual(rules.predict(early, early["terms"][-1], 23, False), 80200)
        self.assertEqual(rules.predict(early, early["terms"][-1] + 1, 23, False), 82500)
        reports = self.frames[7]["trials"]["all"]
        for r in reports[12:]:
            self.assertEqual(r[3], [200, 200])
            self.assertEqual(r[-1][0][-1], [study.ERROR])
            self.assertEqual(r[-1][1][-1], [])
        self.assertEqual(self.summary["actual"]["all"]["sum"]["retries"], 24)

    def test_partial_error_cannot_replace_prior(self):
        state = rules.empty("UTC")
        complete = self.frames[0]["trials"]["plan"][12]
        rules.remember(state, complete, 0)
        partial = deepcopy(self.frames[7]["trials"]["all"][12])
        partial[3].pop()
        partial[-1].pop()
        study.check_cart(partial, 12, 7, "return", 1, partial[1], partial[2])
        with self.assertRaises(ValueError):
            study.check_cart(partial, 12, 7, "return", 2, partial[1], partial[2])
        rules.remember(state, partial, 7)
        self.assertEqual(state[12][0], 0)

    def test_adaptive_uses_only_observed_carts(self):
        state = rules.empty("UTC")
        for offer in self.frames[0]["trials"]["all"]:
            rules.remember(state, offer, 0)
        slot = study.next_cart(state, {})
        self.assertNotIn(slot, study.transitions(self.shop, 2))
        self.assertGreater(state[slot][1][3], rules.LIMITS[slot])
        self.assertNotEqual(
            study.next_cart(state, {slot: study.expected(slot, 1)}), slot
        )
        self.assertIsNone(
            study.next_cart(state, {i: study.expected(i, 1) for i in range(24)})
        )

    def test_calls_and_continuity(self):
        all_carts = self.summary["actual"]["all"]["sum"]
        self.assertEqual(
            (all_carts["immediate"], all_carts["late"], all_carts["cart"]), (76, 0, 456)
        )
        for name in rules.TRIAL:
            counts = self.summary["actual"][name]["sum"]
            self.assertEqual(counts["public"], 18 * rules.charge(name))
            self.assertEqual(counts["calls"], counts["public"] + counts["cart"])
            self.assertLessEqual(counts["calls"], 108)
            self.assertEqual(counts["prime"], 168)
            self.assertEqual(counts["wrong"], 0)
            self.assertLessEqual(counts["proved_immediate"], counts["immediate"])
            self.assertLessEqual(counts["proved_late"], counts["late"])
            self.assertLessEqual(counts["immediate"] + counts["late"], 76)
            self.assertLessEqual(counts["immediate"], 48)

    def test_reject_tampering_by_replaying_decisions(self):
        for key in (
            "orders",
            "announce",
            "board",
            "edited",
            "sku",
            "shipping",
            "roles",
            "error",
            "clock",
            "cart_list",
            "declared_price",
            "choice",
            "unexpected",
        ):
            shop = deepcopy(self.shop)
            r = shop["frames"][1]
            repeat = shop["frames"][7]
            match key:
                case "orders":
                    shop["orders"] += 1
                case "announce":
                    r["public"]["announced"][1] += 5
                case "board":
                    r["after"]["markers"][0] = "fault"
                case "edited":
                    r["public"]["modified"] = "fault"
                case "sku":
                    r["fresh"][2][0] = 4
                case "shipping":
                    r["fresh"][0][-1][0][2:4] = [0, 65700]
                case "roles":
                    r["trials"].pop("all")
                case "error":
                    repeat["trials"]["all"][12][-1][0][4] = []
                case "clock":
                    repeat["public"]["at"] = repeat["public"]["terms"][-1]
                case "cart_list":
                    r["trials"]["plan"].pop()
                case "declared_price":
                    r["public"]["prices"][1] += 1
                case "choice":
                    r["trials"]["plan"].reverse()
                case "unexpected":
                    r["trials"]["lag"].append(r["trials"]["plan"][0])
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.verify_store(shop, "UTC")

    def test_dynamic_cart_order(self):
        stores = json.loads(study.ADAPTIVE.read_bytes())
        summary = self.summary["followup"]["sum"]
        self.assertEqual(summary["opportunities"], 76)
        self.assertEqual(summary["prime"], 168)
        self.assertEqual(summary["public"], 0)
        self.assertEqual(
            (summary["immediate"], summary["late"], summary["calls"]), (32, 6, 94)
        )
        self.assertLessEqual(summary["calls"], 108)
        self.assertLessEqual(summary["immediate"], 48)
        self.assertEqual(summary["wrong"], 0)
        for affected in ("cart", "reorder", "control"):
            damaged = deepcopy(stores[0])
            first = damaged["frames"][1]
            if affected == "cart":
                first["trials"]["adaptive"].pop()
            if affected == "reorder":
                first["trials"]["adaptive"].reverse()
            if affected == "control":
                first["fresh"][3][-1][0][3] += 1
            with self.subTest(affected=affected), self.assertRaises(ValueError):
                study.verify_adaptive(damaged, "UTC")

    def test_seller_signal_vs_private_evidence(self):
        actual = self.summary["actual"]
        expected = {
            "near": (14, 20, 14, 108),
            "boundary": (26, 8, 26, 108),
            "lag": (0, 28, 0, 63),
            "fill": (18, 15, 18, 108),
            "plan": (27, 14, 19, 72),
            "search": (27, 14, 19, 108),
        }
        for name, scores in expected.items():
            row = actual[name]["sum"]
            with self.subTest(name=name):
                self.assertEqual(
                    tuple(
                        row[k]
                        for k in ("immediate", "late", "proved_immediate", "calls")
                    ),
                    scores,
                )
        self.assertEqual(actual["plan"]["phase"]["cancel"]["over"], 10)
        self.assertEqual(actual["plan"]["phase"]["surprise"]["immediate"], 0)
        for row in self.summary["independent"].values():
            self.assertEqual(row["adaptive"]["matched"], row["ceiling"])
