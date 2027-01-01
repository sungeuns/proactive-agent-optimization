"""Independent checks of both six-case recordings. No displays or services."""

import json
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_resume_shop as shop


@contextmanager
def edited(obj, key, new):
    old = obj[key]
    obj[key] = new
    try:
        yield
    finally:
        obj[key] = old


class InitialTrial(unittest.TestCase):
    load = staticmethod(shop.initial)
    frames, unknown, gap = 15976, 1, 34
    dwell = (3476, 3477, 3484, 3490, 3491)
    slack = 594
    late_rise, remaining = 402, 98

    @classmethod
    def setUpClass(cls):
        with (
            patch.object(shop.run, "measure", side_effect=AssertionError),
            patch.object(shop.run, "process", side_effect=AssertionError),
        ):
            cls.doc = cls.load()
            cls.results = shop.grade(cls.doc)
        cls.cases = {row["case"]: row for row in cls.doc["cases"]}

    def test_inventory_and_carts(self):
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        self.assertEqual(len(self.cases), 6)
        carts = []
        exits = []
        for case in self.cases.values():
            exits.append(case["enroll"][1]["exit"])
            for step in case["steps"]:
                carts.extend(step["carts"].values())
            for cycle in case["rounds"]:
                exits.append(cycle["review"][1]["exit"])
                carts.extend(cycle.get("confirmed", {}).values())
                carts.extend(cycle["carts"].values())
            carts.extend(case["rise_carts"].values())
        self.assertEqual(exits, [0] * 15)
        self.assertEqual(self.results["workers"], len(exits))
        self.assertEqual(len(carts), 66)
        self.assertEqual(self.results["carts"], len(carts))
        for _, quote, _ in carts:
            self.assertEqual(quote["fee"], 4000)
            self.assertEqual(quote["unit"] + 4000, quote["total"])

    def test_unique_private_crossings_and_reissue(self):
        row = self.cases["return"]
        self.assertEqual(
            [step["carts"]["SKU0000"][1]["total"] for step in row["steps"]],
            [99000, 102000, 99000],
        )
        first, second = row["rounds"]
        low = first["reopened"]["resume_100"][1]
        high = first["reopened"]["resume_102"][1]
        self.assertEqual(low["pin"], high["pin"])
        self.assertEqual(low["pending"]["origin"], row["steps"][-1]["edit"][1]["at"])
        self.assertIsNone(high["pending"])
        a, b = (json.loads(round_["packet"]["resume"]) for round_ in row["rounds"])
        self.assertEqual(a["rows"], b["rows"])
        self.assertEqual(a["rows"][0][2], [[99000, 101999, low["pending"]["origin"]]])
        self.assertGreater(b["at"], a["at"])
        after = second["reopened"]["resume_100"][1]
        self.assertEqual(after["claimed"], low["pending"]["origin"])
        self.assertEqual(after["outcome"], "accepted")
        self.assertIsNone(after["pending"])
        self.assertNotEqual(low["pin"], after["pin"])

    def test_recovery_and_negative_controls(self):
        result = self.results["cases"]
        for case, counts in {
            "direct": [2, 0],
            "return": [1, 0],
            "below": [0],
            "peer": [0],
            "withdraw": [0],
            "expired": [0, 2],
        }.items():
            self.assertEqual([r["accepted"] for r in result[case]["rounds"]], counts)
        old, fresh = result["expired"]["rounds"]
        self.assertGreater(old["attempt_ms"], old["firm_ms"])
        self.assertGreater(fresh["at"], old["at"] + old["firm_ms"])
        for arm in ("current_100", "resume_100"):
            self.assertEqual(old["status"][arm], "expired")
            self.assertEqual(fresh["status"][arm], "accepted")
        self.assertEqual(result["expired"]["rise_after_sale_ms"], self.late_rise)
        self.assertEqual(result["expired"]["firm_before_sale_ms"], self.remaining)
        self.assertEqual(
            set(result["withdraw"]["rounds"][0]["status"].values()), {"withdrawn"}
        )

    def test_visible_frames_support_timely_claims(self):
        arms = self.results["arms"]
        for arm, n in {
            "current_100": 2,
            "resume_100": 3,
            "current_102": 0,
            "resume_102": 0,
        }.items():
            self.assertEqual(arms[arm]["eligible"], 3 if n else 0)
            self.assertEqual(arms[arm]["timely"], n)
            self.assertEqual(arms[arm]["accepted"], n)
        self.assertEqual(sum(v["frames"] for v in arms.values()), self.frames)
        self.assertEqual(sum(v["unknown"] for v in arms.values()), self.unknown)
        self.assertEqual(self.results["gap_ms"], self.gap)
        visible = [
            stats
            for case in self.results["cases"].values()
            for stats in case["screens"].values()
            if stats["accepted"]
        ]
        self.assertEqual(len(visible), 5)
        self.assertEqual(tuple(sorted(r["ms"] for r in visible)), self.dwell)
        self.assertEqual(min(r["cleared_before_ms"] for r in visible), self.slack)
        for row in self.cases.values():
            for screen in row["screens"].values():
                self.assertLessEqual(
                    {sample[1] for sample in screen["samples"]},
                    {"blank", "unknown", "SKU0000=99000"},
                )

    def test_reject_tampered_host_price_pin_reissue_and_clock(self):
        row = self.cases["direct"]
        cycle, second = row["rounds"]
        notify = cycle["attempts"]["resume_100"]["notify"]
        pending = cycle["reopened"]["resume_100"][1]["pending"]
        for obj, key, value in (
            (self.doc["after"], "orders", 1),
            (row["enroll"][1], "exit", 1),
            (cycle["packet"], "pin", "e" * 64),
            (cycle["carts"]["SKU0000"][1], "total", 98000),
            (cycle["review"][1], "exit", 7),
            (pending, "origin", pending["origin"] - 1),
            (notify[0], "cutoff", notify[0]["cutoff"] + 1),
            (second["reopened"]["resume_100"][1], "claimed", 0),
            (second["attempts"]["resume_100"], "notify", notify),
            (row["rise"], 0, cycle["packet"]["at"]),
        ):
            with (
                self.subTest(key=key),
                edited(obj, key, value),
                self.assertRaises(ValueError),
            ):
                shop.verify(self.doc)

    def test_reject_wrong_visible_total_and_hidden_screen(self):
        screens = self.cases["direct"]["screens"]
        samples = screens["resume_100"]["samples"]
        frame = next(r for r in samples if r[1] == "SKU0000=99000")
        with edited(frame, 1, "SKU0000=98000"), self.assertRaises(ValueError):
            shop.verify(self.doc)
        with (
            edited(screens["resume_102"], "samples", samples),
            self.assertRaises(ValueError),
        ):
            shop.verify(self.doc)


class FinalTrial(InitialTrial):
    load = staticmethod(shop.read)
    frames, unknown, gap = 16428, 0, 41
    dwell = (3471, 3476, 3476, 3485, 3490)
    slack = 454
    late_rise, remaining = 392, 0

    def test_only_consent_expiry_code_changed(self):
        initial = shop.initial()
        original = initial["sources"]
        latest = self.doc["sources"]
        self.assertEqual(original[shop.CORE], shop.HISTORICAL_SOURCES[shop.CORE])
        self.assertEqual(
            latest[shop.CORE],
            "80c3c0e974d175d2e2d8da9cff2873d8788b4d17246f72b3665d6f78db52b4aa",
        )
        self.assertEqual(original | {shop.CORE: latest[shop.CORE]}, latest)
        self.assertLess(
            initial["cases"][-1]["rise"][2], self.doc["cases"][0]["steps"][0]["edit"][0]
        )
        with edited(self.doc, "sources", original), self.assertRaises(ValueError):
            shop.grade(self.doc)
