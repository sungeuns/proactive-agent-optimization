"""Verify frozen loss, clock and virtual-display evidence without a live shop."""

import gzip
import hashlib
import struct
import unittest
from collections import Counter
from copy import deepcopy
from itertools import pairwise
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_tail_screen as screen

ARMS = ("current_html", "history_html", "direct", "tail4")
SKUS = ("SKU0000", "SKU0001")
FAULTS = {
    "price": "held",
    "stock": "held",
    "denied": "denied",
    "expired": "expired",
    "withdraw": "withdrawn",
}


def varints(*numbers):
    raw = bytearray()
    for n in numbers:
        while n >= 128:
            n, digit = divmod(n, 128)
            raw.append(128 + digit)
        raw.append(n)
    return bytes(raw)


def tail_wire(boards, edit):
    """Rebuild evidence including messages intentionally never delivered."""
    t = len(boards)
    header = struct.pack(">QQ", edit["at"] // 1000 * 1000, edit["until"])
    if t == 1:
        return header + b"T" + varints(t, *boards[0])
    rows = []
    for i, current in enumerate(boards[-1]):
        high = current
        rises = []
        for age, previous in enumerate(reversed(boards[-5:-1]), 1):
            if previous[i] > high:
                rises.append(varints(previous[i] - high, age))
                high = previous[i]
        if rises:
            rows.append(varints(i, current, len(rises)) + b"".join(rises))
    if not rows:
        return b""
    return header + b"W" + varints(t, 2, 4, len(rows)) + b"".join(rows)


class TailScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(screen.run, "measure", side_effect=AssertionError):
            cls.doc = screen.read()
            cls.results = screen.grade(cls.doc)
        cls.cases = {r["case"]: r["steps"] for r in cls.doc["cases"]}

    def test_summary_distinguishes_starts_and_original_deadlines(self):
        self.assertEqual(len(self.cases), 21)
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["before"], {"orders": 0, "sessions": 1})
        self.assertEqual(
            [
                self.results[k]
                for k in (
                    "states",
                    "carts",
                    "blackouts",
                    "calls",
                    "max_gap",
                    "duration",
                )
            ],
            [75, 108, 31, 40, 33, [544, 562]],
        )
        metrics = (
            "single",
            "correct_start",
            "original_deadline",
            "missed",
            "calls",
            "messages",
            "dropped",
            "body",
            "initial",
            "with64",
            "empty_samples",
        )
        for arm, expected in {
            "current_html": (12, 6, 11, 11, 10, 54, 31, 10092, 3878, 13548, 584),
            "history_html": (16, 16, 15, 7, 13, 54, 31, 21622, 6145, 25078, 584),
            "direct": (6, 6, 6, 17, 5, 27, 19, 716, 504, 2444, 1555),
            "tail4": (15, 15, 15, 8, 12, 44, 24, 1322, 504, 4138, 761),
        }.items():
            row = self.results["arms"][arm]
            self.assertEqual(tuple(row[k] for k in metrics), expected)
            self.assertEqual(
                (row["eligible"], row["reachable"], row["frames"]), (23, 16, 2084)
            )
            self.assertEqual((row["controls"], row["silent"]), (66, 66))
            for key in (
                "duplicates",
                "unwanted",
                "unrequested",
                "unknown",
                "late",
                "wrong",
                "short",
            ):
                self.assertEqual(row[key], 0)

    def test_sparse_wire_cost_and_silence_during_every_skip(self):
        counts = {arm: Counter() for arm in ARMS}
        gaps = []
        blackouts = 0
        for case, steps in self.cases.items():
            boards = []
            for t, step in enumerate(steps, 1):
                edit = step["edit"][1]
                boards.append(tuple(sum(edit["items"][k][:2]) for k in SKUS))
                raw = tail_wire(boards, edit)
                if raw:
                    self.assertEqual(
                        step["wire"]["tail4"],
                        {
                            "sha256": hashlib.sha256(raw).hexdigest(),
                            "raw": len(raw),
                            "gzip": len(gzip.compress(raw, compresslevel=6, mtime=0)),
                        },
                    )
                else:
                    self.assertNotIn("tail4", step["wire"])
                # All intermediate ticks are skipped except two observations.
                blackout = 1 < t < len(steps) and (case, t) not in {
                    ("different", 3),
                    ("no_duplicate", 2),
                }
                blackouts += blackout
                self.assertEqual(
                    set(step["sync"]), set() if blackout else set(step["wire"])
                )
                for arm, wire in step["wire"].items():
                    cost = min(wire["raw"], wire["gzip"])
                    if t == 1:
                        counts[arm]["initial"] += cost
                    else:
                        counts[arm].update(body=cost, messages=1, dropped=int(blackout))
                if t == 1:
                    self.assertNotIn("screens", step)
                    continue
                self.assertEqual(set(step["carts"]), set(SKUS))
                for arm in ARMS:
                    panel = step["screens"][arm]
                    samples = panel["samples"]
                    gaps.extend(b[2] - a[0] for a, b in pairwise(samples))
                    if arm in step["sync"]:
                        self.assertFalse(panel["retry"][1]["cards"])
                        self.assertEqual(
                            bool(panel["first"][1]["cards"]), bool(panel["notify"])
                        )
                    else:
                        self.assertEqual(set(panel), {"screen", "samples", "notify"})
                        self.assertFalse(panel["notify"])
                        self.assertGreaterEqual(samples[-1][0] - samples[0][2], 200)
                        self.assertTrue(
                            all(label == "blank" for _, label, _ in samples)
                        )
                        counts[arm]["empty_samples"] += len(samples)
        self.assertEqual(blackouts, 31)
        self.assertEqual(max(gaps), 33)
        for arm, counts_by_key in counts.items():
            for k, v in counts_by_key.items():
                self.assertEqual(self.results["arms"][arm][k], v)

    def test_reconstruct_active_episodes_and_original_deadlines_from_pixels(self):
        counts = {arm: Counter() for arm in ARMS}
        for name, steps in self.cases.items():
            origins = {}
            eligible, reachable = set(), set()
            seen = {a: set() for a in ARMS}
            previous = steps[0]["edit"][1]["items"]
            for t, step in enumerate(steps[1:], 2):
                current = step["edit"][1]["items"]
                for k in SKUS:
                    if sum(current[k][:2]) > 100000:
                        origins.pop(k, None)
                    elif sum(previous[k][:2]) > 100000:
                        origins[k] = t
                previous = current
                if name in FAULTS and t == len(steps):
                    continue
                for k, start in origins.items():
                    eligible.add((k, start))
                    if step["sync"]:
                        reachable.add((k, start))
                for arm, panel in step["screens"].items():
                    samples = panel["samples"]
                    cards = panel.get("first", [None, {"cards": []}])[1]["cards"]
                    live = {k: quote[1]["total"] for k, quote in step["carts"].items()}
                    expected = ",".join(f"{k}={live[k]}" for k, _, _ in cards)
                    visible = [
                        i for i, (_, label, _) in enumerate(samples) if label != "blank"
                    ]
                    if not cards:
                        self.assertFalse(visible)
                        continue
                    self.assertEqual(visible, list(range(visible[0], visible[-1] + 1)))
                    self.assertTrue(all(samples[i][1] == expected for i in visible))
                    self.assertGreaterEqual(
                        samples[visible[-1]][0] - samples[visible[0]][2], 420
                    )
                    cleared = samples[visible[-1] + 1][2]
                    self.assertLess(cleared, step["deadline"])
                    for k, total, reported in cards:
                        self.assertEqual(total, live[k])
                        start = origins[k]
                        self.assertNotIn((k, start), seen[arm])
                        seen[arm].add((k, start))
                        counts[arm].update(
                            single=1,
                            correct_start=int(start == reported),
                            original_deadline=int(
                                cleared < steps[start - 1]["deadline"]
                            ),
                        )
            for arm in ARMS:
                row = self.results["cases"][name][arm]
                self.assertEqual(
                    (row["eligible"], row["reachable"], row["single"]),
                    (len(eligible), len(reachable), len(seen[arm])),
                )
        for arm, row in counts.items():
            for k, v in row.items():
                self.assertEqual(v, self.results["arms"][arm][k])

    def test_faults_and_boundary_cases(self):
        for name, status in FAULTS.items():
            step = self.cases[name][-1]
            self.assertTrue(step["sync"]["tail4"]["reply"]["pending"])
            self.assertEqual(step["screens"]["tail4"]["first"][1]["status"], status)
            for panel in step["screens"].values():
                self.assertFalse(panel["notify"])
                self.assertTrue(
                    all(label == "blank" for _, label, _ in panel["samples"])
                )
        rows = self.results["cases"]
        self.assertEqual(rows["four_changes"]["tail4"]["original_deadline"], 1)
        self.assertEqual(rows["too_old"]["tail4"]["single"], 0)
        self.assertEqual(rows["too_old"]["history_html"]["single"], 1)
        self.assertEqual(rows["too_old"]["history_html"]["original_deadline"], 0)
        self.assertEqual(rows["same_total"]["tail4"]["correct_start"], 2)
        self.assertEqual(rows["same_total"]["current_html"]["single"], 0)
        self.assertEqual(rows["no_duplicate"]["tail4"]["calls"], 1)
        self.assertEqual(rows["closed"]["tail4"]["reachable"], 0)
        self.assertEqual(rows["closed"]["tail4"]["eligible"], 1)

    def test_modified_evidence_fails_pins_and_semantic_validation(self):
        for raw in (b"{", b'{"cases":[],"cases":[]}', screen.FILE.read_bytes() + b" "):
            source = Mock()
            source.read_bytes.return_value = raw
            with patch.object(screen, "FILE", source), self.assertRaises(ValueError):
                screen.read()
        cases = self.doc["cases"]
        first = cases[0]["steps"][1]
        live = first["screens"]["tail4"]
        for path, value in (
            ((0, 1, "wire", "tail4", "sha256"), "0" * 64),
            ((1, 1, "wire", "tail4", "gzip"), 0),
            ((1, 1, "wire", "direct", "raw"), 0),
            ((1, 1, "sync", "tail4"), first["sync"]["tail4"]),
            ((1, 1, "screens", "tail4", "notify"), live["notify"]),
            ((1, 1, "screens", "direct", "first"), live["first"]),
            ((1, 1, "screens", "history_html", "samples", 1, 1), "SKU0000=99000"),
            ((1, 2, "sync", "tail4", "reply", "pending", SKUS[0], "origin"), 3),
            ((0, 1, "edit", 1, "until"), 1),
            ((0, 1, "deadline"), first["deadline"] + 1000),
            ((0, 1, "carts", SKUS[0], 1, "total"), 98000),
            ((0, 1, "sync", "tail4", "start"), 0),
            ((0, 1, "screens", "tail4", "notify", 0, "at"), first["deadline"]),
            ((0, 1, "screens", "tail4", "retry", 0), live["first"][0]),
            (
                (0, 1, "screens", "tail4", "retry", 1, "cards"),
                live["first"][1]["cards"],
            ),
            ((0, 1, "screens", "tail4", "samples", 1, 0), 0),
            ((0, 1, "screens", "tail4", "screen"), 0),
        ):
            i, t, *fields = path
            replacement = deepcopy(cases[i])
            target = replacement["steps"][t]
            for key in fields[:-1]:
                target = target[key]
            target[fields[-1]] = value
            doc = self.doc | {"cases": [*cases[:i], replacement, *cases[i + 1 :]]}
            with self.subTest(path=path), self.assertRaises(ValueError):
                screen.grade(doc)

    def test_notify_call_is_insufficient_without_correct_pixels(self):
        doc = deepcopy(self.doc)
        samples = doc["cases"][1]["steps"][-1]["screens"]["tail4"]["samples"]
        for frame in samples:
            if frame[1] != "blank":
                frame[1] = "SKU0000=100000"
        row = screen.grade(doc)["arms"]["tail4"]
        self.assertEqual(
            (row["calls"], row["wrong"], row["single"], row["missed"]), (12, 1, 14, 9)
        )
