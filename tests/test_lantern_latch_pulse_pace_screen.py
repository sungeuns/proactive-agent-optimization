"""Read only the pinned virtual displays, including ticks without a visit."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import groupby, pairwise
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_pace_screen as screen

ARMS = ("current_html", "history_html", "bell", "range")
SKUS = ("SKU0000", "SKU0001")
BLOCKED = {
    "rise_before_cart": "held",
    "out_of_stock": "held",
    "withdrawn": "withdrawn",
    "denied": "denied",
    "expired": "expired",
}


def totals(step):
    return {k: sum(step["edit"][1]["items"][k][:2]) for k in SKUS}


class ScreenEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(screen.run, "measure", side_effect=AssertionError):
            cls.doc = screen.read()
            cls.report = screen.grade(cls.doc)
        cls.cases = {c["case"]: c["steps"] for c in cls.doc["cases"]}

    def test_count_actual_visits_and_eligible_episodes_from_price_edits_and_carts(self):
        self.assertEqual(len(self.cases), 17)
        self.assertEqual(self.doc["after"], self.doc["before"])
        self.assertEqual(self.doc["after"], {"orders": 0, "sessions": 1})
        observed = Counter()
        count = Counter()
        for name, steps in self.cases.items():
            self.assertEqual(len(steps), 4)
            self.assertEqual(set(steps[0]["sync"]), set(ARMS))
            self.assertNotIn("screens", steps[0])
            prices = totals(steps[0])
            bell, entry = [], []
            visits = {arm: [] for arm in ARMS}
            cases = set()
            for tick, step in enumerate(steps[1:], 2):
                current = totals(step)
                self.assertEqual(set(step["carts"]), set(SKUS))
                count["carts"] += len(step["carts"])
                fallen = {k for k in SKUS if prices[k] > current[k]}
                crossed = {k for k in fallen if current[k] <= 100000 < prices[k]}
                if fallen:
                    bell.append(tick)
                if crossed:
                    entry.append(tick)
                for sku in crossed:
                    quote = step["carts"][sku][1]
                    if (
                        quote["stock"]
                        and quote["total"] == current[sku]
                        and name not in {"withdrawn", "denied", "expired"}
                    ):
                        cases.add((sku, tick))
                for arm, raw in step["hints"].items():
                    self.assertEqual(bool(raw), bool(fallen))
                    observed[arm] += len(bytes.fromhex(raw))
                for arm in step["sync"]:
                    visits[arm].append(tick)
                prices = current
            times = {
                "current_html": 4,
                "history_html": 4,
                "bell": min(bell, default=4),
                "range": min(entry, default=4),
            }
            details = self.report["cases"][name]
            self.assertEqual(visits, {k: [t] for k, t in times.items()})
            self.assertEqual(details["visits"], times)
            count["states"] += len(steps)
            count["eligible"] += len(cases)
            for arm, metrics in details["arms"].items():
                self.assertEqual(metrics["eligible"], len(cases))
                self.assertEqual(metrics["single"] + metrics["missed"], len(cases))
                self.assertEqual(
                    metrics["hint_bytes"],
                    sum(len(bytes.fromhex(s["hints"].get(arm, ""))) for s in steps[1:]),
                )
        self.assertEqual(count, Counter(states=68, carts=102, eligible=15))
        self.assertEqual(observed, Counter(bell=50, range=271))
        for key in ("states", "carts"):
            self.assertEqual(count[key], self.report[key])

    def test_independent_visible_runs_and_silent_samples(self):
        silent = Counter()
        calls = set()
        lengths = []
        gaps = []
        for arm, expected in zip(
            ARMS,
            ((6, 4, 5831), (7, 5, 12309), (6, 5, 11149), (12, 10, 11740)),
            strict=True,
        ):
            seen = Counter()
            for steps in self.cases.values():
                seen["gzip"] += sum(
                    s["sync"][arm]["gzip"] for s in steps if arm in s["sync"]
                )
                for t, step in enumerate(steps[1:], 2):
                    panel = step["screens"][arm]
                    samples = panel["samples"]
                    seen["frames"] += len(samples)
                    gaps.extend(b[2] - a[0] for a, b in pairwise(samples))
                    if arm not in step["sync"]:
                        self.assertEqual(set(panel), {"screen", "samples", "notify"})
                        self.assertEqual(panel["notify"], [])
                        self.assertTrue(all(frame[1] == "blank" for frame in samples))
                        self.assertGreaterEqual(samples[-1][0] - samples[0][2], 200)
                        silent[arm] += len(samples)
                        seen["unread"] += 1
                        continue
                    self.assertEqual(panel["retry"][1]["cards"], [])
                    for call in panel["notify"]:
                        calls.add((panel["screen"], call["id"]))
                        seen["calls"] += 1
                    runs = [
                        (key, list(run))
                        for key, run in groupby(samples, key=lambda x: x[1])
                        if key != "blank"
                    ]
                    cards = panel["first"][1]["cards"]
                    self.assertEqual(len(runs), int(bool(cards)))
                    for label, frames in runs:
                        self.assertEqual(
                            label, ",".join(f"{sku}={price}" for sku, price, _ in cards)
                        )
                        self.assertEqual(panel["notify"][0]["key"], label)
                        lengths.append(frames[-1][0] - frames[0][2])
                        self.assertEqual(samples[-1][1], "blank")
                        self.assertLess(samples[-1][2], step["deadline"])
                        for sku, price, origin in cards:
                            self.assertEqual(price, step["carts"][sku][1]["total"])
                            self.assertTrue(
                                totals(steps[origin - 2])[sku] > 100000 >= price
                            )
                            self.assertEqual(origin, t)
                            seen["single"] += 1
            stats = self.report["arms"][arm]
            self.assertEqual((seen["single"], seen["calls"], stats["gzip"]), expected)
            self.assertEqual(seen["unread"], 34)
            self.assertEqual(seen["frames"], 2350)
            for k in ("single", "calls", "frames", "gzip"):
                self.assertEqual(stats[k], seen[k])
            self.assertEqual(
                (stats["reads"], stats["silent"], stats["controls"]), (17, 87, 87)
            )
            self.assertEqual(stats["correct_start"], seen["single"])
            self.assertEqual(stats["signals"], 25 if arm in ("range", "bell") else 0)
            for k in (
                "duplicates",
                "wrong",
                "unwanted",
                "unrequested",
                "short",
                "late",
                "unknown",
            ):
                self.assertEqual(stats[k], 0)
        self.assertEqual([silent[k] for k in ARMS], [1271, 1271, 1285, 1275])
        self.assertEqual((len(calls), self.report["calls"]), (24, 24))
        self.assertEqual([min(lengths), max(lengths)], [546, 562])
        self.assertEqual(self.report["duration"], [546, 562])
        self.assertEqual((max(gaps), self.report["max_gap"]), (36, 36))

    def test_adverse_controls_and_counterexamples(self):
        for case, reason in BLOCKED.items():
            step = self.cases[case][-1]
            for arm in ARMS:
                self.assertTrue(step["sync"][arm]["reply"]["pending"])
                panel = step["screens"][arm]
                self.assertEqual(panel["first"][1]["status"], reason)
                self.assertFalse(panel["notify"])
                self.assertTrue(all(frame[1] == "blank" for frame in panel["samples"]))
                if case == "expired":
                    self.assertGreaterEqual(panel["first"][0], step["deadline"])
        for name, expected in {
            "inside": (0, 0, 0, 0),
            "outside": (0, 0, 0, 0),
            "return": (0, 1, 1, 1),
            "at_limit": (0, 0, 0, 1),
            "short": (0, 0, 1, 1),
            "two": (0, 0, 0, 2),
            "too_early": (2, 2, 1, 1),
            "different": (1, 1, 1, 1),
        }.items():
            arms = self.report["cases"][name]["arms"]
            self.assertEqual(tuple(arms[k]["single"] for k in ARMS), expected)
        self.assertEqual(
            self.report["cases"]["too_early"]["arms"]["range"]["missed"], 2
        )
        final = self.cases["different"][-1]["screens"]
        first = self.cases["different"][1]["screens"]
        self.assertEqual(first["range"]["first"][1]["cards"], [[SKUS[0], 99000, 2]])
        self.assertEqual(
            final["history_html"]["first"][1]["cards"], [[SKUS[1], 98000, 4]]
        )

    def test_bad_recordings_and_edited_hashes_rejected(self):
        for raw in (b"{", b'{"cases":[],"cases":[]}', screen.FILE.read_bytes() + b" "):
            source = Mock()
            source.read_bytes.return_value = raw
            with patch.object(screen, "FILE", source), self.assertRaises(ValueError):
                screen.read()
        for path, replacement in (
            (("after", "orders"), 1),
            (("sources", "tools/lantern_latch_pulse_pace.py"), "0" * 64),
            (("cases", 0, "case"), "other"),
            (("cases", 0, "steps", 0, "publication", "prices", SKUS[0]), 1),
            (("cases", 0, "steps", 1, "publication", "steps", 0, 2, 0, 2), 98000),
            (("cases", 0, "steps", 1, "hints", "range"), ""),
            (("cases", 0, "steps", 1, "sync", "range", "sha256"), "0" * 64),
            (("cases", 0, "steps", 1, "sync", "range", "reply", "may_display"), True),
            (("cases", 0, "steps", 1, "carts", SKUS[0], 1, "total"), 97000),
            (("cases", 0, "steps", 1, "deadline"), 10**15),
            (("cases", 0, "steps", 1, "screens", "current_html", "notify"), [{}]),
            (
                ("cases", 0, "steps", 1, "screens", "history_html", "samples", 1, 1),
                "unknown",
            ),
            (
                ("cases", 0, "steps", 1, "screens", "range", "retry", 1, "cards"),
                [[SKUS[0], 99000, 2]],
            ),
            (("cases", 0, "steps", 1, "screens", "range", "notify", 0, "id"), 0),
            (("cases", 0, "steps", 1, "screens", "range", "screen"), 0),
            (("cases", 0, "steps", 1, "screens", "range", "samples", 1, 2), -1),
        ):
            # Copy only the modified case. The raw-file check and the semantic
            # grade are separate checks, so edits must fail even without a pin.
            doc = self.doc | {
                "cases": [deepcopy(self.doc["cases"][0]), *self.doc["cases"][1:]],
                "after": self.doc["after"].copy(),
                "sources": self.doc["sources"].copy(),
            }
            target = doc
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = replacement
            with self.subTest(path=path), self.assertRaises(ValueError):
                screen.grade(doc)

    def test_correct_notification_request_with_wrong_pixels_is_a_miss(self):
        doc = deepcopy(self.doc)
        panel = doc["cases"][0]["steps"][1]["screens"]["range"]
        for frame in panel["samples"]:
            if frame[1] != "blank":
                frame[1] = "SKU0000=100000"
        row = screen.grade(doc)["cases"]["short"]["arms"]["range"]
        self.assertEqual(
            (row["calls"], row["wrong"], row["missed"], row["single"]), (1, 1, 1, 0)
        )
