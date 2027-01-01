"""Exercise timing, consent-independent price hints, stale SKUs and on-screen proof."""

import re
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_wake_trial as trial

A, B = trial.SKUS


class WakeTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()
        cls.report = trial.grade(cls.doc)
        cls.sale = cls.doc["rows"][1]["edit"][1]

    def test_each_process_recovers_both_crossings_at_its_first_wake(self):
        report = self.report
        self.assertEqual(report["published_bytes"], 1)
        self.assertEqual(report["notifications"], 4)
        counts = {
            "signal": (3, 1, 1),
            "fast": (4, 0, 3),
            "late": (3, 1, 1),
            "lost": (2, 0, 1),
        }
        expected = {
            A: {"origin": 2, "total": 99000, "through": 2},
            B: {"origin": 2, "total": 98000, "through": 2},
        }
        for name, log in self.doc["arms"].items():
            arm = report["arms"][name]
            self.assertEqual(
                (arm["checks"], arm["signals"], arm["timers"]), counts[name]
            )
            self.assertEqual(arm["wake_lag_ms"], log["events"][1][0] - self.sale["at"])
            self.assertGreaterEqual(arm["wake_lag_ms"], report["publish_lag_ms"])
            self.assertEqual(log["events"][1][1]["result"]["pending"], expected)
            for _, event in log["events"][2:]:
                self.assertEqual(
                    event["result"]["pending"],
                    {A: expected[A]} if name == "late" else {},
                )
            self.assertTrue(all(abs(n) <= 500 for n in arm["timer_errors_ms"]))
            if arm["signals"]:
                self.assertTrue(0 <= arm["pipe_ms"] < 1000)
            else:
                self.assertIsNone(arm["pipe_ms"])

    def test_screen_time_and_missed_opportunities_include_the_short_sale(self):
        for name, stats in self.report["arms"].items():
            live = {A, B} if name in ("signal", "fast") else {B}
            count = len(live)
            self.assertEqual(stats["eligible"], 2)
            self.assertEqual(stats["expired_before_wake"], 2 - count)
            self.assertEqual(stats["carts"], count)
            self.assertEqual(stats["single_origin"], count)
            self.assertEqual(stats["single"], count)
            self.assertEqual(stats["missed"], 2 - count)
            self.assertEqual(stats["notifications"], 1)
            self.assertEqual(stats["shared_appearances"], 2 if count == 2 else 0)
            self.assertGreaterEqual(stats["visible_ms"][0], 420)
            self.assertLessEqual(stats["gap_ms"], 100)
            self.assertEqual(set(stats["visible_lag_ms"]), live)
            samples = self.doc["arms"][name]["screen"]["samples"]
            for sku in live:
                first = next(stop for _, label, stop in samples if sku in label)
                self.assertEqual(stats["visible_lag_ms"][sku], first - self.sale["at"])
                self.assertGreater(first - self.sale["at"], stats["wake_lag_ms"])
                self.assertGreater(stats["cleared_margin_ms"][sku], 0)
            for key in (
                "expired_carts",
                "late",
                "short",
                "wrong",
                "duplicates",
                "unrequested",
                "unknown_frames",
            ):
                self.assertEqual(stats[key], 0)

    def test_listener_and_callback_without_any_pixels_get_zero_credit(self):
        doc = deepcopy(self.doc)
        for sample in doc["arms"]["signal"]["screen"]["samples"]:
            sample[1] = "blank"
        result = trial.grade(doc)["arms"]["signal"]
        self.assertEqual(
            (result["signals"], result["notifications"], result["single"]), (1, 1, 0)
        )
        self.assertEqual(result["missed"], 2)
        self.assertEqual(result["visible_lag_ms"], {})

    def test_late_extra_pixels_are_not_a_success(self):
        doc = deepcopy(self.doc)
        for sample in doc["arms"]["lost"]["screen"]["samples"]:
            if sample[1] != "blank":
                sample[1] = f"{A}=99000,{B}=98000"
        result = trial.grade(doc)["arms"]["lost"]
        self.assertEqual(
            (result["single"], result["unrequested"], result["late"]), (1, 1, 1)
        )
        self.assertEqual(set(result["visible_lag_ms"]), {B})

    def corrupt(self, path, value):
        copy = deepcopy(self.doc)
        obj = copy
        for k in path[:-1]:
            obj = obj[k]
        self.assertNotEqual(trial.canonical(obj[path[-1]]), trial.canonical(value))
        obj[path[-1]] = value
        with self.subTest(path=path), self.assertRaises(ValueError):
            trial.grade(copy)

    def test_exported_merchant_prices_and_dates_determine_the_one_byte_hint(self):
        raw = self.doc["rows"][1]["export"][1]
        dates = re.findall(r"/([^,]+),KR:::", raw)
        self.assertEqual(len(set(dates)), 2)
        for value in (
            raw.replace(dates[0], dates[1]),
            raw.replace("95000 KRW", "96000 KRW", 1),
            raw.replace("KR:::4000 KRW", "KR:::3000 KRW", 1),
            re.sub(r"WC-[0-9]+", "WC-999999999", raw, count=1),
            self.doc["rows"][0]["export"][1],
        ):
            self.corrupt(("rows", 1, "export", 1), value)
        for path, value in (
            (("sources",), {}),
            (("after", "orders"), 1),
            (("approved_until",), 1),
            (("rows", 0, "publish", 1), "!"),
            (("rows", 1, "publish", 1), "!!"),
            (("rows", 1, "publish", 1), ""),
            (("rows", 1, "publish", 1), "SKU0000"),
            (("rows", 1, "publish", 0), 0),
            (("rows", 1, "edit", 1, "until", A), self.sale["until"][B]),
            (("rows", 1, "edit", 1, "items", B, 0), 93000),
        ):
            self.corrupt(path, value)

    def test_real_recheck_reasons_and_post_visit_state(self):
        for path, value in (
            (("fast", "opened"), 0),
            (("late", "enroll", 1, "through"), 2),
            (("signal", "events", 0, 1, "reason"), "timer"),
            (("signal", "events", 1, 1, "reason"), "timer"),
            (("lost", "events", 1, 1, "reason"), "signal"),
            (("fast", "events", 1, 1, "result", "pending", A, "origin"), 1),
            (("late", "events", 1, 1, "result", "pending"), {}),
            (("late", "events", 2, 1, "result", "pending"), {}),
            (("signal", "events", 2, 1, "result", "status"), "updated"),
            (("fast", "events", 3, 1, "result", "unknown"), [B]),
            (("lost", "events"), self.doc["arms"]["lost"]["events"][:1]),
        ):
            self.corrupt(("arms",) + path, value)

    def test_timers_do_not_drift_or_reset_on_signal(self):
        for name, i in (
            ("signal", 2),
            ("fast", 1),
            ("fast", 2),
            ("fast", 3),
            ("late", 2),
            ("lost", 1),
        ):
            events = self.doc["arms"][name]["events"]
            offset = i * 4000 if name == "fast" else 12000
            self.corrupt(("arms", name, "events", i, 0), events[0][0] + offset + 501)
        signal = self.doc["arms"]["signal"]
        self.corrupt(("arms", "signal", "events", 1, 0), signal["sent"] + 1000)
        self.corrupt(("arms", "late", "sent"), self.sale["until"][A] - 1)
        self.corrupt(("arms", "signal", "sent"), signal["events"][1][0] + 1)

    def test_cart_expiry_amounts_and_serial_screen_evidence(self):
        first_id = self.doc["arms"]["signal"]["screen"]["notify"][0]["id"]
        for name, path, value in (
            ("signal", ("carts", A, 1, "until"), self.sale["until"][B]),
            ("fast", ("carts", A, 1, "fee"), 0),
            ("fast", ("carts", B, 1, "quantity"), True),
            ("late", ("carts",), self.doc["arms"]["signal"]["screen"]["carts"]),
            ("lost", ("carts", B, 1, "currency"), "USD"),
            ("signal", ("first", 1, "cards", 0, 2), 1),
            ("lost", ("retry", 1, "status"), "accepted"),
            ("late", ("notify", 0, "id"), first_id),
            ("lost", ("notify", 0, "key"), "other"),
            ("late", ("samples", 0, 0), 0),
            ("fast", ("samples",), []),
        ):
            self.corrupt(("arms", name, "screen") + path, value)

    def test_digest_pin(self):
        with patch.object(trial, "PIN", "0" * 64), self.assertRaises(ValueError):
            trial.read()
