"""Pixel evidence, interrupted senders and host replacement in the card replay."""

import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_card as audit


class FrameBounds(unittest.TestCase):
    @staticmethod
    def make(start, end):
        return [
            [t, ("1" if start <= t <= end else "0") + "0" * 11, t + 10]
            for t in range(0, 5150, 10)
        ]

    def test_conservative_intervals_and_deadline(self):
        for first, last, expected, timely in (
            (400, 3410, 3000, True),
            (410, 3410, 2990, False),
            (400, 4970, 4560, True),
            (400, 4980, 4570, False),
        ):
            frame = self.make(first, last)
            self.assertEqual(audit.coverage(frame), 10)
            result = audit.screen(frame, 0)
            self.assertEqual(result["ms"], expected)
            self.assertEqual(result["cleared"], last + 20)
            self.assertEqual(result["single"], timely)

    def test_overlaps_separate_episodes_and_unknown_pixels(self):
        for label, count, peak in (("2", 2, 2), ("0", 2, 1), ("?", 1, 1)):
            frames = self.make(100, 4200)
            frames[50][1] = label + "0" * 11
            event = audit.screen(frames, 0)
            self.assertGreater(event["ms"], 3000)
            self.assertFalse(event["single"])
            self.assertEqual(event["cards"], count)
            self.assertEqual(event["peak"], peak)
            self.assertEqual(event["unknown"], int(label == "?"))

    def test_all_frame_clocks_and_coverage(self):
        frames = self.make(100, 4200)
        for broken in (
            frames[:-20],
            frames[10:],
            frames[:50] + frames[62:],
            frames[:50] + frames[49:],
            [[0, "0" * 11, 10], *frames[1:]],
            [[0, "0" * 12, True], *frames[1:]],
            [[0, "0" * 12, 121], *frames[13:]],
        ):
            with self.assertRaises(ValueError):
                audit.coverage(broken)
        for turn in (0, 1):
            # 120ms spacing is allowed. A 121ms start OR end interval is not.
            sparse = deepcopy(frames[:50] + frames[61:])
            self.assertEqual(audit.coverage(sparse), 120)
            sparse[50][2 if turn else 0] += 1
            with self.assertRaises(ValueError):
                audit.coverage(sparse)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = audit.read()
        cls.report = audit.grade(cls.doc)
        cls.rows = {row["name"]: row for row in cls.doc["rows"]}
        cls.sources = {row["case"]: row for row in audit.prior.read()["cases"]}

    def test_sender_and_host_gate_can_straddle_the_last_millisecond(self):
        row = deepcopy(self.rows["before_send"])
        final = row["attempts"][1]
        final.update(start=1300, ready=1368, at=1369, end=1371)
        final["offers"] = ["empty", "ready", "ready"] * 4
        final["outcomes"] = ["skipped", "shown", "late"] * 4
        final["remaining"] = ["empty", "empty", "review"] * 4
        self.assertEqual(audit.review(row)["after_html"], [1369])
        final["at"] = 1368
        with self.assertRaises(ValueError):
            audit.review(row)
        final["at"] = 1370
        with self.assertRaises(ValueError):
            audit.review(row)

    def test_twelve_lanes_and_two_owner_faults(self):
        expected = {
            "before": {"direct", "no_ack"},
            "after": {"direct", "before_send"},
            "surface": {"direct", "before_send", "no_ack"},
        }
        hidden = {
            "before": {"hidden", "hidden_no_ack"},
            "after": {"hidden", "hidden_before"},
            "surface": {"hidden", "hidden_before", "hidden_no_ack"},
        }
        for arm in audit.ARMS:
            policy, form = arm.split("_")
            history = form in {"table", "run"}
            success = expected[policy] | (hidden[policy] if history else set())
            stat = self.report["methods"][arm]
            self.assertEqual(stat["eligible"], 8)
            self.assertEqual(stat["timely"], len(success))
            self.assertEqual(
                stat["duplicates"], (1 + int(history)) if policy == "after" else 0
            )
            self.assertEqual(stat["unwanted"], 0)
            self.assertEqual(stat["unknown"], 0)
            self.assertEqual(stat["shown"], stat["painted"])
            self.assertLessEqual(stat["gap_ms"], 120)
            for case, channels in self.report["cases"].items():
                event = channels[arm]
                with self.subTest(case=case, arm=arm):
                    self.assertEqual(event["timely"], case in success)
                    if event["timely"]:
                        self.assertEqual(event["cards"], 1)
                        self.assertGreaterEqual(event["ms"], 3000)
                        self.assertLess(event["cleared"], 5000)
                    if event["cards"] == 2:
                        self.assertEqual(
                            event["peak"], 1 if case == "owner_after" else 2
                        )
                    if not event["eligible"]:
                        self.assertEqual(event["cards"], 0)
                    if case in ("owner_before", "owner_after"):
                        retry = self.rows[case]["attempts"][1]
                        self.assertEqual(
                            retry["offers"][audit.ARMS.index(arm)],
                            "empty" if policy == "before" else "late",
                        )
                        self.assertEqual(event["cards"], int(case == "owner_after"))
                        self.assertLess(event["ms"], 3000)

    def test_reject_fabricated_source_receiver_and_process_outcomes(self):
        for name, path, value in (
            ("direct", ("requests", 0, "quote", "fee"), 5000),
            ("direct", ("requests", 1, "ticket", "total"), 98000),
            ("hidden", ("requests", 2, "ticket"), None),
            ("hidden", ("attempts", 0, "offers", 0), "ready"),
            ("before_send", ("attempts", 0, "code"), 0),
            ("hidden_before", ("attempts", 1, "offers", 6), "ready"),
            ("no_ack", ("attempts", 0, "remaining"), ["empty"] * 12),
            ("hidden_no_ack", ("attempts", 1, "outcomes", 11), "shown"),
            ("owner_before", ("reset",), None),
            ("owner_after", ("reset",), 999999),
            ("equal", ("attempts", 1, "at"), 1),
            ("shipping", ("attempts", 1, "remaining", 4), "empty"),
            ("withdrawn", ("requests", 3, "consent"), True),
            ("late", ("requests", 3, "sale"), 0),
        ):
            row = deepcopy(self.rows[name])
            where = row
            for part in path[:-1]:
                where = where[part]
            where[path[-1]] = value
            with self.subTest(case=name, field=path), self.assertRaises(ValueError):
                audit.ledger(
                    row,
                    self.sources[row["source"]],
                    {arm: Counter() for arm in audit.ARMS},
                )

    def test_a_report_of_paint_cannot_substitute_for_pixels(self):
        for name, label in (("direct", "0"), ("equal", "1"), ("no_ack", "2")):
            row = deepcopy(self.rows[name])
            for item in row["frames"]:
                if 800 < item[0] < 3000:
                    item[1] = label + item[1][1:]
            with self.subTest(case=name), self.assertRaises(ValueError):
                audit.ledger(
                    row,
                    self.sources[row["source"]],
                    {arm: Counter() for arm in audit.ARMS},
                )
