"""Independent regression checks for timed quotes and isolated native displays."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import timedelta
from pathlib import Path

from optional import activation as trial
from optional import activation_batch as batch
from optional import activation_live
from tools import card_kit
from tools.sale_times import parse_time
from tools.sale_wake import schedule

DATE = "2027-01-18T00:"
T0 = DATE + "00:00Z"
END = DATE + "01:10Z"


class Timers(unittest.TestCase):
    def test_real_clock_utc_and_return(self):
        due = schedule("2027-01-18T09:00:00+09:00", END, T0, END, checks=3)
        self.assertEqual(due["review_at"], [T0, DATE + "00:04Z", DATE + "00:08Z"])
        self.assertEqual(due["display_before"], DATE + "00:10Z")
        self.assertTrue(due["needs_live_check"])
        self.assertEqual(
            schedule(T0, END, DATE + "00:08Z", END, checks=3)["review_at"],
            [DATE + "00:08Z"],
        )
        self.assertFalse(schedule(T0, END, DATE + "00:09Z", END)["review_at"])
        self.assertEqual(
            schedule(T0, END, T0, DATE + "01:04Z")["review_at"], [T0, DATE + "00:02Z"]
        )

    def test_permitted_window_and_unique_checks(self):
        for delta in range(-3, 76):
            now = (parse_time(T0) + timedelta(seconds=delta)).isoformat()
            for count in (1, 2, 3):
                plan = schedule(T0, END, now, END, checks=count)
                ticks = list(map(parse_time, plan["review_at"]))
                self.assertEqual(sorted(set(ticks)), ticks)
                self.assertLessEqual(len(ticks), count)
                self.assertEqual(bool(ticks), delta <= 8)
                for t in ticks:
                    self.assertTrue(
                        max(parse_time(T0), parse_time(now))
                        <= t
                        <= parse_time(END) - timedelta(seconds=62)
                    )

    def test_unsupported_inputs(self):
        for invalid in (
            {"checks": 4},
            {"checks": False},
            {"reserve": 0},
            {"lead": 0},
            {"lead": 1.5},
            {"lead": 604801},
        ):
            with self.assertRaises(ValueError):
                schedule(T0, END, T0, END, **invalid)
        for end in (T0, DATE + "01:02", DATE + "01:11.000Z", "not a time"):
            with self.assertRaises(ValueError):
                schedule(T0, end, T0, END)

    def test_agent_archive(self):
        with tempfile.TemporaryDirectory() as root:
            archive = Path(root) / "ow.zip"
            archive.write_bytes(card_kit.package())

            def cmd(*args, expected=0):
                p = subprocess.run(
                    [sys.executable, "-I", "-B", archive, *args],
                    check=False,
                    capture_output=True,
                    cwd=root,
                    timeout=10,
                )
                self.assertEqual(p.returncode, expected, p.stderr)
                return json.loads(p.stdout)

            original = trial.ROOT / "examples/return/offer.html"
            self.assertEqual(
                len(
                    cmd(
                        "wake", original, "--now", T0, "--expires", END, "--checks", "3"
                    )["review_at"]
                ),
                3,
            )
            self.assertFalse(
                cmd("wake", original, "--now", END, "--expires", END, expected=3)[
                    "review_at"
                ]
            )
            (Path(root) / "test.json").write_text(
                '[{"id":14,"sku":"P-BOTH","limit_krw":98000,"max_discount_krw":0}]'
            )
            url = cmd("watch", "plan", "test.json")["requests"][0]
            self.assertTrue(url.endswith("&include=14"))
            self.assertNotIn("98000", url)
            self.assertNotIn("P-BOTH", url)
            self.assertNotIn("max_price", url)


class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = activation_live.experiment()
        cls.data = json.loads(cls.live.REPORT.read_bytes())
        cls.report = cls.live.summarize(cls.data)

    def test_original_run_has_unknown_samples(self):
        first = trial.summarize(json.loads(trial.REPORT.read_bytes()))
        self.assertEqual(first["samples"], 35631)
        self.assertEqual(first["eligible"], 6)
        self.assertEqual(first["arms"]["marked"]["unconfirmed"], ["early"])
        self.assertEqual(first["arms"]["marked"]["wrong"], 0)
        self.assertEqual(first["arms"]["item"]["wrong"], 1)
        self.assertEqual(first["arms"]["three"]["correct"], 5)

    def test_repeat_budgets_labelling_and_item_only_failures(self):
        arms = self.report["arms"]
        self.assertEqual(self.report["samples"], 41800)
        self.assertEqual(self.report["eligible"], 6)
        for k, n in {
            "once": 1,
            "middle": 3,
            "last": 4,
            "three": 5,
            "anchored": 4,
            "marked": 4,
            "item": 5,
            "binding": 6,
            "plain": 0,
            "price": 0,
        }.items():
            self.assertEqual(arms[k]["correct"], n)
            self.assertEqual(arms[k]["unconfirmed"], [])
            self.assertEqual(arms[k]["wrong"], 2 if k == "item" else 0)
        self.assertEqual(
            arms["middle"]["logical_checks"], arms["last"]["logical_checks"]
        )
        self.assertNotIn("late", arms["middle"]["display_ms"])
        self.assertNotIn("brief", arms["last"]["display_ms"])
        self.assertEqual(set(arms["binding"]["display_ms"]), set(trial.EXPECTED))
        self.assertTrue(
            all(0 < t < 10000 for t in arms["binding"]["display_ms"].values())
        )

    def test_mismatched_alert_or_evidence(self):
        for change in (
            "amount",
            "late",
            "swap",
            "trace",
            "coupon",
            "decision",
            "expired",
            "wrong read",
        ):
            case = deepcopy(self.data["rows"][0])
            detail = case["reads"][0]["cue"]["reply"]
            if change == "amount":
                detail["cart"]["total"] -= 1
            if change == "late":
                case["reads"][0]["cue"]["to_ms"] += 60000
            if change == "swap":
                detail["binding"]["campaign"] = "next"
            if change == "trace":
                case["frames"][case["mapping"]["binding"]]["states"] = [[0, "blank"]]
            if change == "coupon":
                detail["cart"]["coupon_applied"] = True
            if change == "decision":
                case["log"]["binding"][0]["reason"] = "time"
            if change == "expired":
                detail["binding"]["read"] -= 12
            if change == "wrong read":
                detail["binding"]["matched"] = False
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.live.evaluate(case, 0)

    def test_live_and_description_disagreement(self):
        for row in self.data["rows"]:
            if row["case"] in ("outdated", "unpublished_swap"):
                self.assertEqual(row["log"]["three"][0]["reason"], "mismatch")
                self.assertEqual(
                    row["log"]["binding"][0]["reason"],
                    "candidate" if row["case"] == "outdated" else "other",
                )

    def test_price_and_count_filter_lag(self):
        data = json.loads(batch.REPORT.read_bytes())
        evidence = batch.summary(data)
        for phase, n in zip(batch.PERIODS, [0, 0, 1, 8, 80], strict=True):
            rows = evidence[phase]["methods"]
            for key in ("sale", "budget"):
                self.assertEqual(rows[key]["right"], n)
                self.assertEqual(rows[key]["requests"], 1)
            self.assertEqual(rows["single"]["requests"], 100)
            self.assertEqual(rows["ids"]["requests"], 1)
            self.assertEqual(rows["ids"]["right"], 0 if phase == "before" else 80)
            self.assertEqual(rows["ids"]["right"], rows["single"]["right"])
            self.assertEqual(
                evidence[phase]["sampled_eligible"], 0 if phase == "before" else 4
            )
            self.assertEqual(sum(v["extra"] for v in rows.values()), 0)
        data["waves"]["one"]["jobs"]["row"][0][2] = "pending"
        with self.assertRaises(ValueError):
            batch.summary(data)
