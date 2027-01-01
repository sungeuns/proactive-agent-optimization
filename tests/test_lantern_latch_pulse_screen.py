"""Offline checks for independent truth, native screen evidence and live cart gates."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_screen_trial as trial

A, B = trial.SKUS
ONE = f"{A}=99000"
PAIR = ONE + f",{B}=98000"


class Evidence(unittest.TestCase):
    def test_same_endpoints_can_conceal_distinct_entries(self):
        boards = [
            {A: 99000, B: 101000},
            {A: 102000, B: 100000},
            {A: 99000, B: 98000},
        ]
        self.assertEqual(
            trial.pending(boards),
            {
                A: {"origin": 3, "through": 3, "total": 99000},
                B: {"origin": 2, "through": 3, "total": 98000},
            },
        )
        self.assertEqual(
            trial.pending(boards, current=True),
            {B: {"origin": 3, "through": 3, "total": 98000}},
        )
        self.assertEqual(trial.pending(boards + [{A: 100001, B: 101000}]), {})

    def test_cart_held_due_to_price_or_stock_and_independent_time_bounds(self):
        work = trial.pending([{A: 101000, B: 103000}, {A: 99000, B: 98000}])

        def result(at, amount, fault="none", fresh=1900, deadline=5000):
            return trial.decision(
                work, 2, {A: amount, B: 98000}, fault, at, fresh, deadline
            )

        for amount in (None, 105000, 98000):
            self.assertEqual(result(1899, amount)["cards"], [[B, 98000, 2]])
        self.assertEqual(result(1900, 99000)["status"], "stale")
        self.assertEqual(result(1800, 99000, deadline=2500)["status"], "expired")
        self.assertEqual(result(1799, 99000, deadline=2500)["status"], "accepted")
        self.assertEqual(result(1799, 99000, "withdraw")["status"], "withdrawn")
        self.assertEqual(result(1799, 99000, "denied")["cards"], [])

    def frames(self, *windows):
        def label(t):
            for start, stop, key in windows:
                if start <= t < stop:
                    return key
            return "blank"

        return [[t, label(t), t + 1] for t in range(0, 1451, 50)]

    def trace(self, samples, live=None):
        with patch.object(trial.run, "PANELS", (ONE, PAIR)):
            return trial.periods(samples, 50, 150, live or {A: 99000, B: 98000})

    def test_one_summary_and_two_appearances_of_one_product(self):
        spans, _, _ = self.trace(self.frames((100, 650, PAIR), (700, 1250, ONE)))
        a = trial.score(spans[A], 1300, True, True, 0)
        b = trial.score(spans[B], 1300, True, True, 0)
        self.assertEqual((a["single"], a["duplicates"], a["timely"]), (0, 1, 2))
        self.assertEqual((b["single"], b["duplicates"], b["timely"]), (1, 0, 1))
        self.assertEqual((a["shared_appearances"], b["shared_appearances"]), (1, 1))
        self.assertEqual(trial.score(spans[B], 651, True, True, 0)["late"], 1)
        self.assertEqual(trial.score(spans[B], 652, False, False, 0)["unwanted"], 1)

    def test_unknown_breaks_duration_wrong_price_only_invalidates_one_sku(self):
        data = self.frames((350, 400, "unknown"), (100, 650, PAIR))
        spans, _, unknown = self.trace(data, {A: 99000, B: 97000})
        self.assertEqual(unknown, 1)
        self.assertEqual(len(spans[A]), 1)
        self.assertFalse(spans[A][0]["wrong"])
        self.assertTrue(spans[B][0]["wrong"])
        self.assertEqual(trial.score(spans[A], 1300, True, True, unknown)["short"], 1)
        self.assertEqual(trial.score([], 1300, False, False, unknown)["silent"], 0)

    def test_visibility_uses_latest_first_and_earliest_last_sample_time(self):
        samples = [[0, "blank", 1]]
        samples.extend([t, ONE, t] for t in range(50, 471, 70))
        samples.extend(self.frames()[10:])
        spans, _, _ = self.trace(samples)
        self.assertEqual(trial.score(spans[A], 600, True, True, 0)["single"], 1)
        samples[1][2] += 1
        spans, _, _ = self.trace(samples)
        self.assertEqual(trial.score(spans[A], 600, True, True, 0)["short"], 1)

    def test_missing_sample_or_unrecognized_price_is_not_a_silent_control(self):
        data = self.frames()
        for frames in (
            [],
            data[1:],
            data[:18],
            data[:5] + data[6:],
            self.frames((100, 650, "fake")),
        ):
            with self.assertRaises(ValueError):
                self.trace(frames)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()

    def test_all_trials_and_receipts_accounted_for(self):
        report = trial.grade(self.doc)
        cases = report["cases"]
        self.assertEqual((cases, report["states"]), (17, 43))
        self.assertEqual(report["carts"], 2 * cases)
        self.assertLessEqual(report["gap_ms"], 100)
        self.assertGreaterEqual(report["visible_ms"][0], 420)
        self.assertEqual(
            report["notifications"],
            sum(v["notifications"] for v in report["arms"].values()),
        )
        for arm, tally in report["arms"].items():
            current = arm.startswith("current")
            self.assertEqual((tally["eligible"], tally["controls"]), (13, 21))
            self.assertEqual(
                (tally["cards"], tally["origin_exact"]), (8, 6) if current else (13, 13)
            )
            self.assertEqual(tally["requests"], 2 * cases)
            self.assertEqual(tally["silent"], 21)
            self.assertEqual(tally["single"], 8 if current else 13)
            for key in (
                "duplicates",
                "wrong",
                "late",
                "short",
                "unwanted",
                "unknown_frames",
            ):
                self.assertEqual(tally[key], 0)
            self.assertEqual(sum(report["returned"][arm].values()), 2 * cases)
            self.assertEqual(tally["retry_notifications"], 0)
            self.assertEqual(tally["cards"], tally["notifications"] + tally["shared"])
            for metric, count in tally.items():
                self.assertEqual(
                    count, sum(r[arm][metric] for r in report["by_case"].values())
                )

    def test_accepted_is_separate_from_the_sampled_display(self):
        copy = deepcopy(self.doc)
        for sample in copy["rows"][0]["arms"]["hybrid"]["samples"]:
            sample[1] = "blank"
        item = trial.grade(copy)["by_case"]["single"]["hybrid"]
        self.assertEqual(item["cards"], 1)
        self.assertEqual((item["single"], item["missed"]), (0, 1))

    def test_full_history_reveals_reentry_and_stock_affects_only_one_sku(self):
        replay = trial.grade(self.doc)["by_case"]
        for arm in trial.ARMS:
            both = replay["both_return"][arm]
            self.assertEqual(both["cards"], 0 if arm.startswith("current") else 2)
            self.assertEqual(replay["mixed"][arm]["cards"], 1)
            for case in (
                "stock",
                "price",
                "denied",
                "withdraw",
                "expired",
                "same",
                "closed",
            ):
                self.assertEqual(replay[case][arm]["cards"], 0)

    def test_seller_transfer_cart_and_timing_tampering_is_rejected(self):
        def corrupt(path, replacement):
            copy = self.doc.copy()
            parent = copy
            for key in path[:-1]:
                parent[key] = parent[key].copy()
                parent = parent[key]
            parent[path[-1]] = replacement
            with self.subTest(path=path), self.assertRaises(ValueError):
                trial.grade(copy)

        corrupt(("sources",), {})
        corrupt(("after", "orders"), 1)
        corrupt(("rows", 0, "deadline"), 9999999999999)
        corrupt(("rows", 0, "steps", 0, "edit", 1, "items", A, 1), 3999)
        corrupt(("rows", 0, "steps", 1, "full", "steps", 0, 3), "0" * 64)
        corrupt(("rows", 0, "carts", B, 1, "fee"), 555)
        corrupt(("rows", 0, "carts", A, 1, "currency"), "USD")
        corrupt(("rows", 0, "sync", "hybrid", "answer", "pending", A, "origin"), 1)
        for path in ("init", "sync"):
            for field in ("raw", "gzip", "sha256", "start", "fetched", "answer"):
                corrupt(("rows", 0, path, "history_html", field), 0)
        for arm in trial.ARMS:
            base = ("rows", 0, "arms", arm)
            corrupt(base + ("screen",), 4)
            corrupt(base + ("first", 1, "status"), "unverified")
            corrupt(base + ("retry", 0), 0)
            corrupt(base + ("samples",), [])
            corrupt(base + ("notify", 0, "key"), PAIR)
            corrupt(base + ("notify", 0, "id"), 0)
        for i, row in enumerate(self.doc["rows"]):
            if row["case"] == "price":
                corrupt(("rows", i, "override", 1, "items", A, 0), 95000)
            if row["case"] == "withdraw":
                corrupt(("rows", i, "withdraw", "hybrid", 1, "through"), 1)
            if row["case"] == "mixed":
                corrupt(("rows", i, "carts", A, 1, "stock"), True)
                corrupt(("rows", i, "arms", "hybrid", "retry", 1, "status"), "empty")
