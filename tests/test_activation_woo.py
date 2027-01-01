"""Replay live Woo price and discovery observations without starting a store."""

import json
import unittest

from optional.activation_woo import DURATION, FILES, NAMES, SHIFT, grade


class ActivationWoo(unittest.TestCase):
    def test_qualifying_candidates_once_per_sku(self):
        for trial, path in FILES.items():
            with self.subTest(trial=trial):
                score = grade(json.loads(path.read_bytes()), trial)
                self.assertEqual(score["valid_rows"], 20)
                self.assertEqual(
                    score["matched_rows"], {"all": 20, "sale": 7, "budget": 7}
                )
                self.assertEqual(
                    score["first_matches"], {"all": 4, "sale": 2, "budget": 2}
                )
                self.assertEqual(score["over_60s"], {"all": 4, "sale": 1, "budget": 1})
                self.assertEqual(score["hidden"], {"all": 0, "sale": 13, "budget": 13})
                self.assertEqual(score["checks"]["start"]["all"][:2], [3, 3])
                for arm in ("sale", "budget"):
                    self.assertEqual(score["checks"]["start"][arm], [3, 0, 0])
                    self.assertEqual(score["checks"]["expired"][arm], [1, 0, 2])
                    self.assertEqual(score["over_limit"][arm], 3)
                    self.assertEqual(
                        set(score["lead_ms"][arm]), {NAMES["soon"], NAMES["late"]}
                    )
                    self.assertLess(score["lead_ms"][arm][NAMES["late"]], 60000)
                    self.assertGreater(score["lead_ms"][arm][NAMES["soon"]], 60000)

    def test_matching_include_budget(self):
        store = json.loads(FILES["include"].read_bytes())
        for wave in store["waves"].values():
            search = wave["lists"]
            query = search["query"]
            self.assertEqual(query["sale"], query["all"] + "&on_sale=true")
            self.assertEqual(query["budget"], query["all"] + "&max_price=98000")
            self.assertEqual(len(search["found"]["all"]), 5)
            self.assertLessEqual(max(map(len, query.values())), 128)

    def test_persisted_and_live_prices_diverge_before_task(self):
        for path in FILES.values():
            store = json.loads(path.read_bytes())
            for arm in ("soon", "late"):
                sku = NAMES[arm]
                for key, live, stored in (
                    ("start", 97000, 150000),
                    ("late", 97000, 97000),
                    ("expired", 150000, 97000),
                    ("late_end", 150000, 150000),
                ):
                    wave = store["waves"][key]
                    back = wave["back"][sku]
                    self.assertEqual(back["stored"], stored)
                    self.assertEqual(back["edit"], stored)
                    self.assertEqual(back["index"], [stored, stored == 97000])
                    self.assertEqual(wave["carts"][sku]["total"], live)
                    self.assertEqual(wave["public"][sku]["price"], live)
                    self.assertEqual(back["admin"], live)

    def test_manager_cancellation_and_reschedule(self):
        cancel = NAMES["cancel"]
        moved = NAMES["move"]
        for trial, path in FILES.items():
            data = json.loads(path.read_bytes())
            revoked = data["changed"]["back"][cancel]
            self.assertEqual(revoked["sale"], "")
            self.assertEqual(revoked["from"] is None, trial == "include")
            self.assertEqual(len(revoked["pending"]), 0 if trial == "include" else 2)
            for wave in data["waves"].values():
                self.assertEqual(wave["back"][cancel]["stored"], 150000)
                self.assertEqual(wave["carts"][cancel]["total"], 150000)
                self.assertIn("97000", wave["guest"][cancel]["description"])
                self.assertFalse(wave["guest"][cancel]["active"])
            self.assertEqual(
                data["changed"]["back"][moved]["pending"]["start"][1],
                data["start"] + SHIFT,
            )
            self.assertEqual(data["waves"]["start"]["guest"][moved]["price"], 150000)
            self.assertEqual(data["waves"]["expired"]["guest"][moved]["price"], 97000)

    def test_end_second_exposes_price_but_has_no_lead(self):
        for path in FILES.values():
            store = json.loads(path.read_bytes())
            self.assertEqual(
                [p["cart"]["total"] for p in store["pulses"]],
                [150000, 97000, 97000, 97000],
            )
            self.assertEqual(
                store["pulses"][-1]["finish"] // 1000, store["start"] + DURATION
            )
            self.assertEqual(
                store["waves"]["expired"]["carts"][NAMES["idle"]]["total"], 150000
            )

    def test_reject_misaligned_clock_wrong_cart_or_nonidentical_ids(self):
        for mutation in ("edge", "job", "cart", "list", "saved"):
            store = json.loads(FILES["include"].read_bytes())
            wave = store["waves"]["start"]
            if mutation == "edge":
                store["pulses"][0]["finish"] = store["start"] * 1000
            elif mutation == "job":
                store["jobs"][0]["events"] = []
            elif mutation == "cart":
                wave["carts"][NAMES["late"]]["total"] = 150000
            elif mutation == "list":
                wave["lists"]["query"]["budget"] += "&page=2"
            else:
                wave["back"][NAMES["idle"]]["stored"] = 97000
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                grade(store, "include")
