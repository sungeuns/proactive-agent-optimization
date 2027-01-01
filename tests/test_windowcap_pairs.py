"""Independent schedule and cart checks for both fixed response captures."""

import json
import unittest
from copy import deepcopy

from optional import windowcap_pairs as p


class Pairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = p.load("windowcap")["scenes"]
        cls.second = p.load("windowcap-guard")["scenes"]
        cls.actual = p.report()

    def test_complete_replay(self):
        self.assertEqual(self.actual, json.loads(p.OUT.read_bytes()))
        self.assertEqual(len(set(p.ORDERS)), 24)
        for version, expected in zip(
            p.PINS, [(80, 1664, 1404), (140, 2850, 2590)], strict=True
        ):
            arms = [
                a
                for scene in self.actual[version].values()
                for a in scene["arms"].values()
            ]
            self.assertEqual(
                tuple(
                    sum(s[key] for s in arms) for key in ["offers", "carts", "eligible"]
                ),
                expected,
            )
            for arm in arms:
                self.assertEqual(len(arm["traces"]), 24)
                for row in arm["traces"]:
                    accepted = [x for x in row if x.isupper()]
                    self.assertEqual(len(row), 4)
                    self.assertEqual(len(accepted), len(set(accepted)))

    def test_separate_pairs(self):
        for series, field, pairs in [
            (
                "windowcap",
                "html_end_vs_html",
                [(22, 2, 0), (0, 24, 0), (0, 6, 18), (10, 14, 0)],
            ),
            (
                "windowcap-guard",
                "html_end_vs_csv_end",
                [
                    (0, 24, 0),
                    (0, 24, 0),
                    (12, 12, 0),
                    (0, 24, 0),
                    (0, 18, 6),
                    (0, 20, 4),
                    (0, 24, 0),
                ],
            ),
        ]:
            for scene, expected in zip(
                self.actual[series].values(), pairs, strict=True
            ):
                self.assertEqual(
                    tuple(scene[field][k] for k in ["better", "equal", "worse"]),
                    expected,
                )
        follow = self.actual["windowcap-guard"]
        self.assertEqual(
            [
                follow[k]["arms"]["html_end"]["disabled"]
                for k in ("swapped", "oneEarly", "oneLate")
            ],
            [24, 24, 6],
        )
        self.assertEqual(
            follow["lowerTotal"]["arms"]["html_end"]["totals"],
            {"99999": 24, "100000": 72},
        )

    def test_different_approved_orders_not_interchangeable(self):
        log = deepcopy(self.first["exact"])
        req = log["ticks"][0]["requests"]
        req[0], req[30] = req[30], req[0]
        with self.assertRaisesRegex(ValueError, "cart identity"):
            p.study(1, "exact", log)

    def test_wrong_total_and_boolean_quantity(self):
        log = deepcopy(self.second["lowerTotal"])
        req = log["ticks"][0]["requests"][90]
        receipt = json.loads(req["body"])
        self.assertEqual(receipt["total"], 99999)
        for change in (
            {"total": 100000},
            {"quantity": True},
            {"price": 97500.0},
            {"shipping": -1},
        ):
            req["body"] = json.dumps(receipt | change)
            with self.assertRaises(ValueError):
                p.study(2, "lowerTotal", log)

    def test_price_and_posted_times_are_independently_verified(self):
        log = self.second["swapped"]
        for arm, header in zip(p.ARMS, log["ticks"][0]["offers"], strict=True):
            for before, after in [("97500", "97501"), ("00:00:08Z", "00:00:02Z")]:
                if before in header["body"]:
                    with self.assertRaises(ValueError):
                        p.listings(
                            arm,
                            header["body"].replace(before, after, 1),
                            "swapped",
                            header["at"],
                        )

    def test_interleaved_or_delayed_evidence(self):
        for field, key in [
            ("cart", "start"),
            ("cart", "received"),
            ("late", "start"),
            ("clear", "finish"),
        ]:
            log = deepcopy(self.first["exact"])
            tick = log["ticks"][0]
            row = tick["requests"][0] if field == "cart" else tick[field]
            row[key] = 0 if key == "start" else 2000
            with self.assertRaisesRegex(ValueError, "time order"):
                p.study(1, "exact", log)

    def test_extra_cart_and_missing_slot(self):
        log = deepcopy(self.first["swapped"])
        log["ticks"][3]["requests"][2] = log["ticks"][0]["requests"][2]
        with self.assertRaisesRegex(ValueError, "extra request"):
            p.study(1, "swapped", log)
        log["ticks"].pop()
        with self.assertRaisesRegex(ValueError, "slots"):
            p.study(1, "swapped", log)

    def test_switch_only_after_observed_conflict(self):
        self.assertEqual(p.select("CBAD", {"C": 8, "B": 4}, 1, False), "B")
        self.assertEqual(p.select("CBAD", {"C": 8, "B": 4}, 1, True), "C")
        for series, version in [(self.first, 2), (self.second, 1)]:
            with self.assertRaises(ValueError):
                p.study(version, "swapped", series["swapped"])


if __name__ == "__main__":
    unittest.main()
