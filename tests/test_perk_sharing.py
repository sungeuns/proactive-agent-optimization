"""Offline replay of isolated Woo guest observations, including stale rule controls."""

import json
import unittest
from copy import deepcopy

from optional import perk_sharing as lab


class PerkSharingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(lab.OUT.read_bytes())
        cls.stats = lab.report(cls.raw)

    def test_observed_and_control_quotes(self):
        result = self.stats
        self.assertEqual((result["carts"], result["controls"]), (864, 48))
        self.assertEqual(
            result["eligible_by_policy"], {"plain": 44, "fixed": 136, "restricted": 0}
        )
        self.assertEqual(result["changed_display"], 216)
        self.assertEqual(self.raw["orders"], 0)
        self.assertEqual(
            result["copy_quote"]["A_to_B"],
            {"pairs": 288, "different": 288, "false_alert": 10, "missed": 70},
        )
        self.assertEqual(
            result["copy_quote"]["fixed_to_restricted"]["false_alert"], 136
        )

    def test_no_hidden_use_of_eligibility(self):
        rows = self.stats["screen"]
        self.assertEqual(rows["shelf"]["missed"], 58)
        self.assertEqual(rows["face"]["missed"], 23)
        self.assertEqual(rows["located_face"]["missed"], 5)
        self.assertEqual(rows["all"]["requests"], 4032)
        self.assertEqual(
            rows["declared"],
            {
                "checks": 316,
                "found": 180,
                "missed": 0,
                "excess": 136,
                "requests": 2084,
            },
        )
        self.assertEqual(rows["unknown_basis"]["checks"], 448)
        self.assertEqual(rows["stale_basis"]["missed"], 44)
        self.assertGreater(rows["located_bound"]["requests"], rows["all"]["requests"])
        self.assertEqual(self.stats["shop"]["excl"]["face"]["missed"], 0)

    def test_sensitivity_is_a_replay_of_the_same_guests(self):
        for cap, valid, exact, uncertain in (
            ("90000", 38, 76, 96),
            ("110000", 410, 656, 728),
        ):
            replay = self.stats["sensitivity"][cap]
            self.assertEqual(replay["all"]["checks"], self.stats["carts"])
            self.assertEqual(replay["all"]["found"], valid)
            for name, count in (("declared", exact), ("unknown_basis", uncertain)):
                self.assertEqual(replay[name]["checks"], count)
                self.assertEqual(replay[name]["found"], valid)

    def test_conservative_floor_at_all_caps(self):
        for shop, cart, before, carts in lab.observations(self.raw):
            for zone, guests in carts.items():
                for policy, guest in guests.items():
                    scores = lab.estimates(
                        guest["display"], zone, policy, shop, cart, before
                    )
                    if policy == "restricted":
                        # Different eligibility, same public amount. Still need the private check.
                        self.assertEqual(
                            scores,
                            lab.estimates(
                                guest["display"], zone, "fixed", shop, cart, before
                            ),
                        )
                        continue
                    actual = guest["quote"]["total"]
                    self.assertEqual(scores["declared"], actual)
                    for key in ("bounded", "located_bound", "unknown_basis"):
                        self.assertLessEqual(scores[key], actual)

    def test_visible_price_can_miss_an_exact_match(self):
        panel = self.raw["panels"][lab.MODES.index(("incl", "excl", True))]
        carts = panel["observations"][lab.AMOUNTS.index(100909)]["carts"]
        a, b = carts["A"]["fixed"], carts["B"]["fixed"]
        self.assertEqual(a["display"], {"default": 111000, "located": 111000})
        self.assertEqual(b["display"], {"default": 111000, "located": 100909})
        self.assertEqual((a["quote"]["total"], b["quote"]["total"]), (100000, 90909))

    def test_reject_partial_or_altered_observations(self):
        for path, key, value in (
            ((), "orders", False),
            (("panels", 0, "settings", "A"), "before_coupon", 1),
            (
                ("panels", 1, "observations", 0, "carts", "B", "fixed", "display"),
                "default",
                0,
            ),
            (("panels", 3, "observations", 9, "unprobed", "A", "plain"), "total", 5),
            (("panels", 5, "observations", 7, "carts", "B", "restricted"), "extra", 1),
            (("panels", 7), "observations", []),
        ):
            with self.subTest(key=key):
                raw = deepcopy(self.raw)
                obj = raw
                for part in path:
                    obj = obj[part]
                obj[key] = value
                with self.assertRaises(ValueError):
                    lab.report(raw)
