"""Audit the stored virtual displays only. Never start a display from the test suite."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_clear as study

lab = study.lab
BLANK, EXACT, WRONG = ("0" * 64, "1" * 64, "2" * 64)
TEMPLATES = {BLANK: "blank", EXACT: "exact", WRONG: "wrong"}


def example(*periods, sent=True):
    frames = []
    for t in range(-50, 4201, 50):
        key = EXACT if any(a <= t <= b for a, b in periods) else BLANK
        if not frames or frames[-1][0] != key:
            frames.append([key, []])
        frames[-1][1].append(t)
    return {"sent": [100, 101, 1500] if sent else None, "frames": frames}


class Boundary(unittest.TestCase):
    def test_classify_by_pixels_not_submit_return(self):
        cases = [
            ("clean", [(100, 1100)]),
            ("short", [(100, 1050)]),
            ("boundary", [(100, 1550)]),
            ("overrun", [(100, 1600)]),
            ("first_late", [(1600, 3000)]),
            ("missing", []),
            ("reappeared", [(100, 1200), (1800, 2800)]),
            ("fragmented", [(100, 300), (400, 1450)]),
        ]
        for label, periods in cases:
            with self.subTest(label=label):
                s = study.coverage(example(*periods), TEMPLATES)
                self.assertEqual(s["state"], label)
        self.assertEqual(
            study.coverage(example(sent=False), TEMPLATES)["state"], "suppressed"
        )

    def test_no_credit_for_pre_existing_or_unidentified_pixels(self):
        for bad in (WRONG, "3" * 64, "read-gap"):
            row = example((100, 1450))
            row["frames"][1][0] = bad
            self.assertEqual(study.coverage(row, TEMPLATES)["state"], "invalid")
        row = example((50, 1450))
        self.assertEqual(study.coverage(row, TEMPLATES)["state"], "invalid")

    def test_gap_and_observation_end_fail_closed(self):
        row = example((100, 1450))
        row["frames"][1][1].pop(5)
        self.assertEqual(study.coverage(row, TEMPLATES)["state"], "invalid")
        row = example((100, 1450))
        row["frames"][-1][1] = [1500]
        self.assertEqual(study.coverage(row, TEMPLATES)["state"], "invalid")
        row = example((100, 1450))
        row["frames"][-1][1].append(0)
        with self.assertRaises(ValueError):
            study.coverage(row, TEMPLATES)

    def test_late_reappearance_counts_different_windows_separately(self):
        row = example((100, 1150), (1850, 2200))
        stats = study.coverage(row, TEMPLATES)
        self.assertEqual(stats["pre_span"], 1050)
        self.assertEqual(stats["post_span"], 350)
        self.assertEqual(stats["last_after"], 600)
        self.assertTrue(stats["on_time"] and stats["post"])

    def test_remaining_guard_and_absolute_close(self):
        self.assertEqual(lab.timeout("fixed", 100), 2050)
        self.assertEqual(lab.timeout("remain", 100), 1500)
        self.assertEqual(lab.timeout("margin", 100), 1350)
        self.assertEqual(lab.timeout("ready", 450), 1150)
        self.assertIsNone(lab.timeout("ready", 451))
        self.assertEqual(lab.close_time("close"), 1450)
        self.assertEqual(lab.close_time("delayed"), 2000)
        for mode in lab.POLICIES:
            self.assertIsNone(lab.timeout(mode, 1600))


class Measurement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.data = study.verify()

    def test_rows_rotated_and_whole_coverage(self):
        self.assertEqual(self.data["overall"]["n"], 180)
        for mode in lab.POLICIES:
            self.assertEqual(self.data["by_policy"][mode]["n"], 30)
            for scene in lab.SCENES:
                self.assertEqual(self.data["by_scene"][scene][mode]["n"], 6)
        self.assertEqual(
            self.data["overall"]["frames"],
            sum(
                len(ts)
                for b in self.doc["blocks"]
                for r in b["rows"]
                for _, ts in r["frames"]
            ),
        )

    def test_tampering_changes_assignment_or_timing(self):
        for field in ("policy", "ttl", "template", "pin", "pause", "frame"):
            altered = deepcopy(self.doc)
            row = altered["blocks"][0]["rows"][0]
            if field == "policy":
                row["policy"] = "remain"
            elif field == "ttl":
                row["sent"][2] = 1
            elif field == "template":
                altered["templates"][0] = {}
            elif field == "pin":
                altered["pins"] = {}
            elif field == "pause":
                row["queue"][0][1] = 1
            else:
                row["frames"][0][1][0] = 100000
            with self.subTest(field=field), self.assertRaises(ValueError):
                study.audit(altered)

    def test_recount_late_pixels_independently(self):
        total = 0
        for block in self.doc["blocks"]:
            for lane, row in enumerate(block["rows"]):
                matches = [
                    ts[-1]
                    for h, ts in row["frames"]
                    if self.doc["templates"][lane].get(h) == "exact"
                ]
                total += bool(matches and max(matches) >= 1600)
        self.assertEqual(self.data["overall"]["post"], total)

    def test_visible_before_pause_and_blank_during_pause_do_not_imply_withdrawal(self):
        for block in self.doc["blocks"]:
            if block["scene"] != "return":
                continue
            for lane, row in enumerate(block["rows"]):
                labels = self.doc["templates"][lane]
                pixels = [
                    (t, labels.get(h)) for h, points in row["frames"] for t in points
                ]
                hits = [t for t, label in pixels if t < lab.END and label == "exact"]
                self.assertGreaterEqual(hits[-1] - hits[0], 1000)
                self.assertTrue(
                    any(
                        hits[-1] < t < lab.END and state == "blank"
                        for t, state in pixels
                    )
                )
                self.assertEqual(row["queue"][3][1:], [1, 0, 1])
                still_pending = row["policy"] not in ("close", "ready")
                self.assertEqual(row["queue"][4][1:], [1, 0, int(still_pending)])
                self.assertEqual(
                    any(t >= lab.END and label == "exact" for t, label in pixels),
                    still_pending,
                )

    def test_no_late_visibility_and_correct_clear_are_different_metrics(self):
        rows = self.data["by_policy"]
        for key in ("close", "ready"):
            self.assertEqual(rows[key]["post"], 0)
            self.assertEqual(rows[key]["counts"]["clean"], 18)
        self.assertEqual(rows["ready"]["counts"]["suppressed"], 12)
        self.assertEqual(rows["close"]["counts"]["missing"], 6)
        self.assertEqual(rows["close"]["counts"]["short"], 6)
