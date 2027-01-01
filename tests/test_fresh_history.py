import json
import unittest
from itertools import product

from optional import fresh_history as h
from optional import fresh_history_follow as f


class FreshHistory(unittest.TestCase):
    def test_no_forward_fill_or_future_signup(self):
        header = [
            "obs_id",
            "product_id",
            "provider",
            "recorded_at",
            "price_poisha",
            "price_bdt",
            "obs_seq",
            "is_change",
            "carried_forward",
            "price_outlier",
            "price_implausible",
            "product_median_bdt",
        ]

        def obs(i, date, price, rare="false", copied="false"):
            return [
                str(i),
                "1",
                "STARTECH",
                "2026-" + date,
                str(price),
                "0",
                "1",
                "true",
                copied,
                rare,
                "false",
                "0",
            ]

        stats, panel = h.panel(
            iter(
                [
                    header,
                    obs(1, "04-04 13:00:00", 100),
                    obs(2, "04-04 13:00:00.0001", 90),
                    obs(3, "04-08 00:00:00", 5, "true"),
                    obs(4, "04-09 10:00:00", 10, copied="true"),
                    obs(5, "04-12 01:00:00", 70),
                    obs(6, "05-06 11:00:00", 3),
                ]
            )
        )
        self.assertEqual(stats["copied"], 1)
        self.assertEqual(
            h.calendar(panel, h.STARTS[0], False)["STARTECH"][1],
            (90, [(0, 5), (4, 70)]),
        )
        self.assertEqual(
            h.calendar(panel, h.STARTS[0], True)["STARTECH"][1], (90, [(4, 70)])
        )
        self.assertFalse(h.calendar(panel, h.STARTS[1], False))

    def test_first_later_end(self):
        first, _, by = h.watch(100, [(0, 95), (2, 105), (4, 90), (27, 95)], 5)
        self.assertEqual(first, 0)
        self.assertEqual(
            by["lag_1"], {"checks": 2, "on_first": 0, "first_run": 0, "by_end": 1}
        )
        self.assertEqual(by["lag_3"]["checks"], 1)
        self.assertEqual(by["lag_7"]["checks"], 0)
        self.assertEqual(by["direct"]["checks"], 1)

    def test_small_panels(self):
        for seq in product((94, 95, 96, 101), repeat=5):
            first, _, by = h.watch(100, list(enumerate(seq)), 5)
            target = next((i for i, p in enumerate(seq) if p <= 95), 28)
            self.assertEqual(first, target)
            for key in ("drop", "direct", "change"):
                self.assertEqual(by[key]["on_first"], int(target != 28))
            for lag in (1, 3):
                found = [
                    i for i in range(lag, 5) if seq[i] <= 95 and seq[i - lag] <= 95
                ]
                self.assertEqual(by["lag_" + str(lag)]["by_end"], int(bool(found)))

    def test_missed_signal_and_cross_item_recovery(self):
        result = f.empty()
        f.group([(100, [(0, 90), (1, 90), (2, 90)]), (100, [(1, 105)])], result)
        lost = result["phases"][0]
        self.assertEqual(lost["drop"]["found"], 0)
        self.assertEqual(lost["group"]["found"], 1)
        self.assertEqual(lost["group"]["first"], 0)
        self.assertEqual(lost["group_down"]["found"], 0)
        self.assertEqual(lost["backup_down"]["found"], 1)
        self.assertEqual(result["density"]["changed"]["2"], 3)
        self.assertEqual(result["density"]["changed"]["1"], 2)

    def test_all_receipts_close_group(self):
        result = f.empty()
        f.group([(100, [(0, 95), (2, 90)])] * 4, result)
        self.assertEqual(result["density"]["changed"]["100"], 4)
        self.assertEqual(result["phases"][1]["backup"]["public"], 1)
        self.assertEqual(result["phases"][1]["backup"]["private"], 4)
        self.assertEqual(result["phases"][0]["backup"]["first"], 0)

    def test_stored_counts(self):
        primary = json.loads(h.RESULT.read_bytes())
        h.validate(primary)
        result = json.loads(f.OUT.read_bytes())
        main = primary["reports"]["5"]
        self.assertEqual(result["eligible"], main["watches"]["eligible"])
        grouped = main["groups"]["100"]["changed"]
        self.assertEqual(result["density"]["changed"]["1"], grouped["public"])
        self.assertEqual(result["density"]["changed"]["100"], grouped["members"])
        for method in f.NAMES:
            stats = [row[method] for row in result["phases"]]
            for s in stats:
                self.assertLessEqual(s["first"], s["run"])
                self.assertLessEqual(s["run"], s["found"])
                self.assertLessEqual(s["found"], s["private"])
                self.assertLessEqual(s["found"], result["eligible"])
            if method in ("drop", "group", "group_down"):
                self.assertEqual(sum(s["first"] for s in stats), 4 * result["eligible"])
        primary["reports"]["5"]["checks"]["lag_1"]["on_first"] = 2
        with self.assertRaises(ValueError):
            h.validate(primary)
