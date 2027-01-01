"""Replay the two-shop LotKeep experiment. No DB connection or external account."""

import unittest
from copy import deepcopy

from optional import catch_renew_lotkeep_woo as trial


class LotKeepCart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shops = trial.frozen()
        cls.rows = {(row["pool"], row["scene"]): row for row in cls.shops[0]["rows"]}
        cls.summary = trial.analyze(cls.shops)

    def test_two_installations(self):
        self.assertEqual(self.shops[0]["rows"], self.shops[1]["rows"][::-1])
        self.assertEqual(
            self.summary["observed"],
            {
                "scenes": 60,
                "carts": 720,
                "held": 20,
                "seq_gap": 52,
                "changed_display": 16,
                "same_last": 16,
                "unknown": 8,
            },
        )
        for row in self.rows.values():
            first, middle, last = row["frames"]
            self.assertEqual(first, last | {"last": [0] * 4})
            self.assertEqual(first["menu"], trial.ALL)
            self.assertEqual(middle["last"], row["stored"])
            self.assertEqual(row["stored"], last["last"])

    def test_client_and_alternatives(self):
        for code, total, known in (
            ("11", 24, 24),
            ("12", 28, 28),
            ("21", 32, 28),
            ("22", 32, 28),
            ("all", 116, 108),
        ):
            row = self.summary[code]
            self.assertEqual(row["blocked"], total)
            self.assertEqual(row["pair_hit"], known)
            self.assertEqual(row["pair_false"], 0)
            self.assertEqual(row["pair_miss"], total - known)
            self.assertEqual(row["all_menus_hit"], row["pair_hit"])
            self.assertEqual(row["all_menus_false"], row["pair_false"])
            self.assertEqual(row["unknown_blocked"], total - known)
            self.assertEqual(row["held_blocked"] + row["rule_blocked"], known)
        focus = self.summary["21"]
        for method, hit, unexpected in (
            ("endpoints", 0, 0),
            ("gap", 32, 20),
            ("any_denial", 28, 16),
            ("api", 6, 0),
            ("api_pool", 8, 0),
            ("stock", 12, 0),
            ("pair", 28, 0),
        ):
            self.assertEqual(focus[method + "_hit"], hit)
            self.assertEqual(focus[method + "_false"], unexpected)
            self.assertEqual(focus[method + "_miss"], 32 - hit)
        self.assertEqual(
            self.summary["oracle_21_min_errors"],
            {"ends": 26, "jump": 20, "any": 20, "tuple": 4},
        )

    def test_unknown_is_not_evidence(self):
        for pool in trial.POOLS:
            hidden = self.rows[pool, "other"]
            masked = self.rows[pool, "masked"]
            self.assertEqual(trial.series(hidden), (set(), 3))
            self.assertEqual(trial.series(masked), (set(), 3))
            a, b = hidden["frames"][1], masked["frames"][1]
            self.assertEqual(a | {"carts": b["carts"]}, b)
            self.assertEqual(a["carts"][2], [None, ["lotbell_foreign"]])
            self.assertEqual(b["carts"][2], [288000, []])

    def test_equivalent_public_forms_have_opposite_carts(self):
        for pool in trial.POOLS:
            for scene, label in (("even", {"12", "21"}), ("cap3", {"22"})):
                row = self.rows[pool, scene]
                self.assertEqual(
                    row["frames"][0]["display"], row["frames"][1]["display"]
                )
                self.assertEqual(trial.series(row), (label, 3))
            self.assertEqual(trial.series(self.rows[pool, "open"]), (set(), 1))
            sold = self.rows[pool, "holdAll"]
            self.assertEqual(sold["frames"][1]["display"], sold["frames"][0]["display"])
            self.assertEqual(trial.series(sold), (set(trial.ALL), 3))

    def test_shared_and_separate(self):
        independent = self.rows["separate", "holdBoth"]
        combined = self.rows["shared", "holdBoth"]
        self.assertEqual(trial.series(independent), (set(), 1))
        self.assertEqual(trial.series(combined), ({"12", "21", "22"}, 3))
        self.assertEqual(
            trial.series(self.rows["separate", "holdS"]), ({"12", "22"}, 3)
        )

    def test_reject_bad_seller_and_bad_cart(self):
        original = self.rows["shared", "even"]
        for key, value in [
            ("stored", [0] * 4),
            ("held", [1, 0]),
            ("display", []),
            ("menu", None),
            ("last", [0, 2, True, 0]),
            ("last", [0, 2, 0, 0]),
            ("fields", None),
            ("carts", original["frames"][0]["carts"]),
        ]:
            row = deepcopy(original)
            target = row if key == "stored" else row["frames"][1]
            target[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.scene(row)

    def test_missing_readings(self):
        row = deepcopy(self.rows["separate", "holdQ"])
        row["frames"][2]["carts"][2] = [None, ["lotbell_quantity"]]
        with self.assertRaises(ValueError):
            trial.scene(row)
        with self.assertRaises(ValueError):
            trial.analyze(self.shops[::-1])
        with self.assertRaises(ValueError):
            trial.run("foreign")
