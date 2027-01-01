"""Recheck decisions are local plans. Verify the uncompressed merchant evidence too."""

import base64
import copy
import io
import json
import unittest
import zlib
from itertools import combinations_with_replacement

from optional import catch_fare_slice as trial
from tools import offerwatch_catch_fare_cli as cli

w = cli.w


def command(mode, **data):
    return cli.execute([mode], io.BytesIO(w.encode(data).encode()))


class TestFareScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(trial.FILE.read_bytes())
        cls.doc = json.loads(
            zlib.decompress(base64.b64decode(cls.saved["observations"], validate=True))
        )

    def setUp(self):
        self.ids = self.doc["seed"]["ids"]
        self.first = cli.slices.groups(self.ids)[0]
        self.row = self.doc["cases"][1]["partial"][0]
        self.args = trial.args(self.first, self.row["middle"], self.row["choose"])
        self.args["bills"] = {
            b["sku"]: trial.prev.quote(b) for b in self.row["initial"]
        }

    def test_data_is_replayable_with_distinct_visits(self):
        self.assertEqual(self.saved["report"], trial.verify(self.doc))
        for pair in self.saved["report"]:
            self.assertEqual(pair["full"]["extra"], 100)
            self.assertEqual(pair["full"]["rest"], 630)
            for mode in trial.MODES:
                self.assertEqual(pair[mode]["matched"], 100)
                self.assertLessEqual(pair[mode]["peak_age_ms"], 1000)

    def test_age_and_fee_evidence_matters(self):
        data = copy.deepcopy(self.doc)
        group = data["cases"][1]["partial"][0]
        group["initial"][0]["end"] = group["middle"]["end"] + 1
        with self.assertRaises((ValueError, AssertionError, RuntimeError)):
            trial.verify(data)
        data = copy.deepcopy(self.doc)
        data["cases"][1]["oracle"][0]["total"] += 1
        with self.assertRaises((ValueError, AssertionError, RuntimeError)):
            trial.verify(data)

    def test_groups_have_distinct_scope(self):
        for size in (1, 3, 7, 10, 60, 100):
            groups = command("fare-groups", approved=self.ids, size=size)["groups"]
            self.assertEqual(sum(map(len, groups)), 100)
            self.assertTrue(all(0 < len(g) <= size for g in groups))
            self.assertEqual({k: v for g in groups for k, v in g.items()}, self.ids)
        for size in (False, True, 0, -1, 101):
            with self.assertRaises(ValueError):
                command("fare-groups", approved=self.ids, size=size)

    def test_no_age_bypass(self):
        args = self.args
        expected = [x["sku"] for x in self.row["extra"]]
        self.assertEqual(command("fare-recheck", **args)["recheck"], expected)
        args["now_ms"] += 1001
        self.assertEqual(command("fare-recheck", **args)["recheck"], sorted(self.first))

    def test_exact_reserve_and_missing_rate(self):
        args = self.args
        v = args["bills"]["WX-102"]
        v["checked_ms"] = args["now_ms"] - 800
        self.assertIn("WX-102", command("fare-recheck", **args)["same_amount"])
        v["checked_ms"] -= 1
        self.assertIn("WX-102", command("fare-recheck", **args)["recheck"])
        self.assertIn(
            "WX-102", command("fare-recheck", reserve_ms=0, **args)["same_amount"]
        )
        target = next(p for p in args["products"] if p["sku"] == "WX-102")
        del target["extensions"]["offerwatch_fare"]
        self.assertIn(
            "WX-102", command("fare-recheck", reserve_ms=0, **args)["recheck"]
        )
        args["products"].remove(target)
        self.assertIn("WX-102", command("fare-recheck", **args)["hold"])

    def test_snapshots_must_follow_receipts(self):
        for key in ("consent", "fresh", "kr_single"):
            with self.assertRaises(ValueError):
                command("fare-recheck", **(self.args | {key: False}))
        args = self.args
        for key, value in (
            ("checked_ms", args["requested_ms"] + 1),
            ("stock", False),
            ("sku", "WX-108"),
            ("total", 1),
            ("qty", 2),
        ):
            changed = copy.deepcopy(args)
            changed["bills"]["WX-101"][key] = value
            with self.assertRaises(ValueError):
                command("fare-recheck", **changed)

    def test_cheapest_then_highest_below_cap(self):
        args = {
            k: v
            for k, v in self.args.items()
            if k not in ("bills", "requested_ms", "observed_ms")
        }
        for p in args["products"]:
            del p["extensions"]["offerwatch_fare"]
        args.update(shared_threshold=True, any_one=True, cap=94700)
        result = command("fare-pair", **args)
        self.assertEqual(result["check_first"], ["WX-110", "WX-104"])
        self.assertEqual(len(result["unexamined"]), 8)
        for key in ("shared_threshold", "any_one", "consent", "fresh", "kr_single"):
            with self.assertRaises(ValueError):
                command("fare-pair", **(args | {key: False}))
        for cap, checks in ((94100, ["WX-110"]), (94099, [])):
            args["cap"] = cap
            self.assertEqual(command("fare-pair", **args)["check_first"], checks)

    def test_extremes_work_with_duplicate_prices_and_edges(self):
        for prices in combinations_with_replacement(range(1, 6), 4):
            order = [(u, str(n)) for n, u in enumerate(prices)]
            for cap in range(1, 8):
                chosen = cli.extremes(order, cap)
                self.assertEqual(len(chosen), min(2, sum(p <= cap for p in prices)))
                for threshold in range(1, 7):
                    for flat in (0, 1, 3, 7):
                        accepted = {
                            s
                            for u, s in order
                            if u + (flat if u < threshold else 0) <= cap
                        }
                        self.assertEqual(
                            bool(accepted), bool(accepted.intersection(chosen))
                        )
