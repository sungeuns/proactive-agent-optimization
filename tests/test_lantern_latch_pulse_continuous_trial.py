"""Compare Woo edits, clipped histories, private caps and independent display evidence."""

import re
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_continuous_trial as trial
from tools import lantern_latch_pulse_audit as audit

A, B = trial.SKUS


class History(unittest.TestCase):
    def test_independent_suffix_enumeration_matches_online_stack(self):
        for prices in product((1, 2, 3), repeat=6):
            for k in (1, 2, 4):
                online = audit.Peaks(k)
                for t, price in enumerate(prices, 1):
                    online.push(price, t)
                cut, pairs = trial.summarize(prices, "peaks", k)
                self.assertEqual(
                    (cut, pairs), (online.cut, [list(x) for x in online.pairs])
                )

    def test_final_pair_count_can_hide_earlier_overflow(self):
        first, second = zip(*trial.TOTALS, strict=True)
        self.assertEqual(trial.summarize(first, "peaks", 2), [2, [[99000, 43]]])
        self.assertEqual(
            trial.summarize(first, "peaks", 3), [0, [[102000, 2], [99000, 43]]]
        )
        cut, pairs = trial.summarize(first, "recent")
        self.assertEqual((cut, len(pairs), pairs[0]), (11, 32, [98000, 12]))
        for method in ("recent", "peaks"):
            self.assertEqual(
                trial.summarize(second, method), [0, [[102000, 41], [98000, 43]]]
            )

    def test_existing_eligibility_and_recent_exit(self):
        boards = [dict(zip(trial.SKUS, prices, strict=True)) for prices in trial.TOTALS]
        self.assertEqual(trial.truth(boards[:1], trial.CAPS), {})
        self.assertEqual(trial.truth(boards[:2], trial.CAPS), {})
        self.assertEqual(
            trial.truth(boards, trial.CAPS),
            {
                A: {"origin": 3, "total": 99000, "through": 43},
                B: {"origin": 42, "total": 98000, "through": 43},
            },
        )
        self.assertEqual(set(trial.truth(boards, trial.WIDE)), {B})
        self.assertEqual(
            trial.truth(boards + [trial.WIDE | {B: 103000}], trial.CAPS), {}
        )

    def test_remembered_first_price_resolves_only_the_boundary(self):
        boards = [{A: 101000, B: 100000}, {A: 99000, B: 99000}, {A: 98000, B: 98000}]
        for method in ("peaks", "recent"):
            state = {
                sku: trial.summarize([row[sku] for row in boards], method, 2)
                for sku in trial.SKUS
            }
            result = trial.answer(method, boards, {method: state})
            self.assertEqual(result["unknown"], [])
            self.assertEqual(result["pending"], trial.truth(boards, trial.CAPS))
            self.assertEqual(result["pending"][A]["origin"], 2)


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()
        cls.report = trial.grade(cls.doc)

    def test_true_changes_cannot_fit_in_normal_window(self):
        r = self.report
        self.assertEqual((r["edits"], r["observations"], r["revisions"]), (43, 43, 43))
        self.assertGreaterEqual(r["elapsed_ms"], 42000)
        self.assertGreater(r["min_overlap_ms"], 0)
        self.assertEqual((r["refused"], r["retained"]), (True, 32))
        self.assertEqual(r["pairs"], {"recent": 34, "peaks": 4})
        self.assertEqual(self.doc["follow"]["recent"][1]["unknown"], [A])
        self.assertEqual(self.doc["follow"]["current"][1]["pending"][B]["origin"], 43)
        self.assertEqual(self.doc["follow"]["recent"][1]["pending"][B]["origin"], 42)
        self.assertEqual(
            self.doc["follow"]["wide"][1]["pending"],
            {B: {"origin": 42, "total": 98000, "through": 43}},
        )

    def test_eligible_items_and_origin_accuracy_are_distinct(self):
        arms = self.report["arms"]
        wanted = {
            "current": (2, 1, 0, 0, 0),
            "recent": (2, 1, 1, 1, 0),
            "peaks": (2, 2, 2, 0, 0),
            "wide": (1, 1, 1, 0, 1),
        }
        self.assertEqual(self.report["notifications"], 4)
        for arm, expected in wanted.items():
            row = arms[arm]
            self.assertEqual(
                tuple(
                    row[k]
                    for k in (
                        "eligible",
                        "single",
                        "single_origin",
                        "unknown",
                        "silent",
                    )
                ),
                expected,
            )
            self.assertEqual(row["carts"], row["single"])
            self.assertEqual(row["missed"], row["eligible"] - row["single"])
            self.assertEqual(row["origin_exact"], row["single_origin"])
            self.assertEqual(row["notifications"], 1)
            self.assertLessEqual(row["gap_ms"], 100)
            self.assertGreaterEqual(row["visible_ms"][0], 420)
            for key in (
                "unrequested",
                "unwanted",
                "wrong",
                "late",
                "short",
                "duplicates",
                "unknown_frames",
            ):
                self.assertEqual(row[key], 0)
        self.assertEqual(arms["peaks"]["shared_appearances"], 2)

    def test_no_credit_for_callback_without_pixels(self):
        doc = deepcopy(self.doc)
        for sample in doc["screens"]["peaks"]["samples"]:
            sample[1] = "blank"
        stats = trial.grade(doc)["arms"]["peaks"]
        self.assertEqual(
            (
                stats["notifications"],
                stats["origin_exact"],
                stats["single_origin"],
                stats["missed"],
            ),
            (1, 2, 0, 2),
        )
        self.assertFalse(stats["visible_ms"])

    def test_valid_frame_can_still_be_an_unwanted_or_mispriced_offer(self):
        doc = deepcopy(self.doc)
        for sample in doc["screens"]["wide"]["samples"]:
            if sample[1] != "blank":
                sample[1] = f"{A}=99000,{B}=98000"
        for sample in doc["screens"]["recent"]["samples"]:
            if sample[1] != "blank":
                sample[1] = f"{B}=99000"
        result = trial.grade(doc)["arms"]
        self.assertEqual(result["wide"]["unwanted"], 1)
        self.assertEqual(result["wide"]["unrequested"], 1)
        self.assertEqual(result["wide"]["silent"], 0)
        self.assertEqual(result["recent"]["wrong"], 1)
        self.assertEqual(result["recent"]["single_origin"], 0)

    def corrupt(self, path, value):
        copy = deepcopy(self.doc)
        obj = copy
        for key in path[:-1]:
            obj = obj[key]
        self.assertNotEqual(trial.canonical(obj[path[-1]]), trial.canonical(value))
        obj[path[-1]] = value
        with self.subTest(path=path), self.assertRaises(ValueError):
            trial.grade(copy)

    def test_merchant_identity_prices_deadlines_and_order(self):
        data = self.doc["rows"][24]["export"][1]
        for value in (
            re.sub(r"WC-[0-9]+", "WC-99999999", data, count=1),
            data.replace("95000 KRW", "96000 KRW", 1),
            data.replace("KR:::4000 KRW", "KR:::3000 KRW", 1),
            data.replace("in_stock", "out_of_stock", 1),
            self.doc["rows"][23]["export"][1],
        ):
            self.corrupt(("rows", 24, "export", 1), value)
        for path, value in (
            (("sources",), {}),
            (("after", "orders"), 1),
            (("approved_until",), 1),
            (("rows", 1, "edit", 1, "totals", 0), 99000),
            (("rows", 41, "edit", 1, "totals", 1), 102000),
            (("rows", 42, "edit", 1, "until"), 1),
            (("rows", 42, "normal", 1, "through"), 42),
            (("rows", 35, "capture", 1, "status"), "observed"),
            (("rows", 31, "capture", 1, "observed"), 0),
            (("enroll", "wide", 0), 0),
            (("window", "refused"), False),
            (("window", "retained"), 42),
        ):
            self.corrupt(path, value)

    def test_history_cut_and_policies_are_verified(self):
        for path, value in (
            (("evidence", "recent", A, 0), 10),
            (("evidence", "recent", A, 1, 0, 0), 102000),
            (("evidence", "peaks", A, 1, 0, 1), 11),
            (("evidence", "peaks", B, 1, 0, 1), 40),
            (("follow", "current", 1, "pending", B, "origin"), 42),
            (("follow", "recent", 1, "unknown"), []),
            (("follow", "recent", 1, "pending", B, "origin"), 43),
            (("follow", "peaks", 1, "pending", A, "origin"), 43),
            (
                ("follow", "wide", 1, "pending"),
                self.doc["follow"]["peaks"][1]["pending"],
            ),
        ):
            self.corrupt(path, value)

    def test_receipt_replay_screen_timing_and_unique_ids(self):
        common = self.doc["screens"]["current"]["notify"][0]["id"]
        for path, value in (
            (("current", "carts", B, 1, "currency"), "USD"),
            (("recent", "carts", B, 1, "quantity"), True),
            (("recent", "notify", 0, "id"), common),
            (("peaks", "carts", A, 1, "until"), 1),
            (("peaks", "carts", A, 1, "fee"), 0),
            (("peaks", "first", 1, "cards", 0, 2), 43),
            (("peaks", "retry", 1, "status"), "accepted"),
            (("peaks", "notify", 0, "key"), "other"),
            (("peaks", "samples"), []),
            (("wide", "samples", 0, 0), 0),
        ):
            self.corrupt(("screens",) + path, value)

    def test_archive_pin(self):
        with patch.object(trial, "PIN", "0" * 64), self.assertRaises(ValueError):
            trial.read()
