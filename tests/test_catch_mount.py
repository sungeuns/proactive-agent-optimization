"""Verify that only a pre-insertion failure is recovered by the new display owner."""

from copy import deepcopy
from unittest import TestCase

from optional import catch_mount as audit


class Mounted(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = audit.read()
        cls.result = audit.grade(cls.doc)
        cls.series = audit.report()

    def test_same_cart_same_sender_and_actual_pixels(self):
        original, fast, current = self.series
        self.assertEqual([r["total"] for r in self.series], [1572, 1490, 1535])
        self.assertEqual([r["median"] for r in self.series], [400, 76, 73])
        self.assertEqual(
            original["counts"],
            [[2, 0], [2, 1], [3, 0]] * 2 + [[4, 0], [4, 2], [6, 0]] * 2,
        )
        self.assertEqual(
            current["counts"],
            [[2, 0], [3, 2], [4, 0]] * 2 + [[4, 0], [5, 3], [7, 0]] * 2,
        )
        for case, lanes in current["rows"].items():
            for i, (count, _, peak, timely) in enumerate(lanes):
                before = fast["rows"][case][i]
                if case == "owner_before" and i % 3 == 2:
                    self.assertEqual((count, peak, timely), (1, 1, True))
                    self.assertEqual(before, [0, 0, 0, False])
                else:
                    self.assertEqual([count, peak, timely], [before[0], *before[2:]])
        for m in self.result["methods"].values():
            self.assertEqual((m["unknown"], m["unwanted"], m["late"]), (0, 0, 0))
            self.assertEqual(m["shown"], m["painted"])
            self.assertLessEqual(m["gap_ms"], 120)

    def test_interruption_after_swap_still_fails(self):
        reset = self.result["cases"]["owner_after"]
        for form in audit.cold.FORMS:
            event = reset["surface_" + form]
            self.assertEqual(event["cards"], 1)
            self.assertTrue(0 < event["ms"] < 3000)
            self.assertFalse(event["timely"])
            after = reset["after_" + form]
            self.assertEqual(
                (after["cards"], after["peak"], after["timely"]), (2, 1, False)
            )

    def test_cannot_change_admission_or_evidence(self):
        for key in ("timing", "pixels", "template", "cart", "rebind"):
            row = deepcopy(self.doc)
            item = row["rows"][6]
            if key == "timing":
                item["attempts"][1]["start"] = 0
            elif key == "pixels":
                for sample in item["frames"]:
                    sample[1] = sample[1][:-1] + "0"
            elif key == "template":
                row["templates"][0][1] = "0" * 64
            elif key == "cart":
                item["requests"][3]["quote"]["fee"] += 1
            else:
                item["attempts"][1]["outcomes"][11] = "duplicate"
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.grade(row)

    def test_cannot_score_with_other_renderer(self):
        with self.assertRaises(ValueError):
            audit.cold.grade(self.doc, audit.run.sources())
