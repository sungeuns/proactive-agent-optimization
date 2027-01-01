"""Verify the saved A/B and queue observations without sockets or a desktop."""

import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from optional import native_trials as trial
from optional.native_phases import PLAN
from optional.native_queue import gate
from pilot.display import grade
from pilot.display_cli import compare
from tools import native_report

ROOT = Path(__file__).resolve().parents[1]


def get(key):
    return (ROOT / "results" / ("native-" + key + ".json")).read_bytes()


class Capture(unittest.TestCase):
    def test_copy_interval_and_unknowns(self):
        key = hashlib.sha256(b"image").hexdigest()
        for span, state, result in (
            (1, "blank", [10, "blank"]),
            (1, "exact", [11, "exact"]),
            (3, "blank", [13, "unknown"]),
            (1, None, [11, "unknown"]),
        ):
            screen = Mock(templates={key: state} if state else {})
            screen.pixels.return_value = b"image"
            samples = []
            with patch.object(trial, "now", side_effect=[110, 110 + span]):
                trial.observe([screen], [samples], 100)
            self.assertEqual(samples, [result])

    def test_gate(self):
        base = {
            "at": 1,
            "deadline": 2,
            "available": True,
            "approved": True,
            "total": 700000,
        }
        self.assertEqual(gate(**base), "submit")
        for k, v in (
            ("at", 2),
            ("at", True),
            ("at", -1),
            ("deadline", None),
            ("approved", 1),
            ("available", 0),
            ("available", None),
            ("total", 700001),
            ("total", 700000.0),
        ):
            with self.subTest(key=k, value=v):
                self.assertNotEqual(gate(**{**base, k: v}), "submit")

    def test_report_is_current(self):
        text = native_report.REPORT.read_text(encoding="utf8")
        self.assertEqual(native_report.render(text), text)
        self.assertEqual(len(native_report.records()), 40)


class Replay(unittest.TestCase):
    def read(self, key, size):
        report = json.loads(get(key))
        self.assertIs(report["virtual"], True)
        self.assertEqual(len(report["blocks"]), size)
        self.assertCountEqual(report["templates"].values(), ("blank", "exact", "wrong"))
        return report

    def verify_calendar(self, prefix):
        phase = prefix == "phase-"
        data = self.read(prefix + "calendar", 32 if phase else 10)
        for reader in trial.READERS:
            pair = data["paired"][reader]
            raw = get(prefix + reader)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), pair["sha256"])
            self.assertEqual(compare(raw), pair["summary"])
            export = json.loads(raw)
            self.assertEqual(len(export["observations"]), 2 * len(data["blocks"]))
            for i, b in enumerate(data["blocks"]):
                if phase:
                    self.assertEqual(PLAN[i], {k: b[k] for k in PLAN[i]})
                    self.assertLess(data["setup_exited"], data["worker_ready"])
                    self.assertLess(data["worker_ready"], -250)
                else:
                    self.assertLess(b["setup_exited"], b["worker_ready"])
                    self.assertLess(b["worker_ready"], min(8000, b["announced"]) - 250)
                    self.assertEqual(
                        (b["announced"] // 1000, b["lag"], b["offset"] // 1000),
                        trial.BLOCKS[i % 5],
                    )
                self.assertGreaterEqual(b["activated"], b["announced"] + b["lag"])
                self.assertGreaterEqual(b["restored"], b["deadline"])
                self.assertEqual(b["deadline"], b["announced"] + 2000)
                for j, arm in enumerate(("A", "B")):
                    (row,) = [
                        c
                        for c in b["cases"]
                        if (c["reader"], c["arm"]) == (reader, arm)
                    ]
                    trace = export["observations"][i * 2 + j]
                    self.assertEqual(trace["id"], f"P{i + 1:03}")
                    self.assertEqual(trace["arm"], arm)
                    self.assertEqual(trace["start"], b["activated"])
                    self.assertEqual(trace["end"], b["deadline"])
                    self.assertEqual(
                        grade(
                            samples=trace["samples"],
                            start=b["activated"],
                            end=b["deadline"],
                            max_gap=trial.GAP,
                        ),
                        row["evidence"],
                    )
                    self.assertEqual(row["scheduled"], arm == "B" or reader == "strong")
                    fixed = b["announced"] + b["phase"] * 1000 if phase else 8000
                    self.assertEqual(
                        row["due"],
                        b["announced"] + b["offset"] if row["scheduled"] else fixed,
                    )
                    self.assertGreaterEqual(row["read"], row["due"] + 150)
                    hit = b["activated"] <= row["read"] < b["deadline"]
                    self.assertEqual(
                        row["revision"],
                        2 if hit else 1 if row["read"] < b["activated"] else 3,
                    )
                    self.assertEqual(row["decision"] == "recorded", hit)
                    self.assertEqual("accepted" in row, hit)
                    if hit:
                        (episode,) = row["evidence"]["brackets"]
                        times = [
                            row[k] for k in ("read", "committed", "request", "accepted")
                        ] + [episode["by"], episode["last"]]
                        self.assertEqual(times, sorted(times))
                        self.assertLess(times[-1], b["deadline"])
                    else:
                        self.assertFalse(row["evidence"]["brackets"])
        return data["paired"]

    def test_first_run_retains_unknowns(self):
        pairs = self.verify_calendar("first-")
        self.assertEqual(
            sum(
                a["incomplete"]
                for p in pairs.values()
                for a in p["summary"]["arms"].values()
            ),
            30,
        )

    def test_repeated_calendar(self):
        pairs = self.verify_calendar("")
        self.assertEqual(
            pairs["limited"]["summary"]["eligible_single_timely"],
            {"A_only": 2, "B_only": 4, "both": 4},
        )
        self.assertEqual(
            pairs["strong"]["summary"]["eligible_single_timely"],
            {"neither": 2, "both": 8},
        )

    def test_phase_sweep(self):
        pairs = self.verify_calendar("phase-")
        self.assertCountEqual([p["phase"] for p in PLAN], range(-16, 16))
        self.assertEqual(native_report.rates(), [2, 24, 24, 24])
        self.assertEqual(
            pairs["limited"]["summary"]["eligible_single_timely"],
            {"both": 2, "neither": 8, "B_only": 22},
        )
        self.assertEqual(
            pairs["strong"]["summary"]["eligible_single_timely"],
            {"both": 24, "neither": 8},
        )
        for b in json.loads(get("phase-calendar"))["blocks"]:
            for row in b["cases"]:
                if row["scheduled"]:
                    self.assertEqual(row["decision"] == "recorded", b["lag"] < 1250)

    def test_queue(self):
        data = self.read("queue", 25)
        bad = {"expiry": "late", "revocation": "unauthorized", "reprice": "late"}
        for b in data["blocks"]:
            scenario = b["scenario"]
            if scenario == "controls":
                expected = ["incorrect", "duplicate", "quiet", "quiet"]
            elif scenario == "valid":
                expected = ["hit"] * 4
            else:
                expected = [bad[scenario], "miss", "miss", "hit"]
                sent, recall, held, _ = b["cases"]
                self.assertLess(sent["accepted"][0], sent["resumed"] - 200)
                self.assertLess(recall["closed"], recall["resumed"])
                self.assertEqual(held["accepted"], [])
                self.assertEqual(
                    held["decision"],
                    {
                        "expiry": "expired",
                        "revocation": "revoked",
                        "reprice": "changed",
                    }[scenario],
                )
            for row, outcome in zip(b["cases"], expected, strict=True):
                report = grade(samples=row["samples"], **row["window"])
                self.assertEqual(report, row["evidence"])
                self.assertTrue(report["coverage"])
                self.assertEqual(report["outcome"], outcome)

    def test_recall_race(self):
        data = self.read("recall", 10)
        for block in data["blocks"]:
            for delay, row in zip((-100, 0, 30, 100), block["cases"], strict=True):
                report = grade(samples=row["samples"], **block["window"])
                self.assertEqual(row["delay"], delay)
                self.assertEqual(report, row["evidence"])
                self.assertTrue(report["coverage"])
                self.assertLessEqual(row["close_start"], row["close_reply"])
                if delay > 0:
                    self.assertGreaterEqual(row["close_start"] - row["resumed"], delay)
                    self.assertEqual(report["outcome"], "unauthorized")
                    self.assertLess(report["brackets"][0]["by"], row["close_start"])
                else:
                    self.assertEqual(report["outcome"], "miss")
                    self.assertLessEqual(row["close_start"], row["resumed"])
