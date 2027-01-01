"""Small classified traces, without any platform or capture dependencies."""

import unittest
from itertools import product

from pilot.display import grade


def trace(*samples, **options):
    return grade(samples=samples, start=0, end=60, **options)


class DisplayTests(unittest.TestCase):
    def test_exact_bracket_and_persistent_pixels(self):
        report = trace((-1, "blank"), (0, "blank"), (1, "exact"), (2, "exact"), (60, "exact"))
        self.assertEqual(report["outcome"], "hit")
        self.assertEqual(report["baseline"], -1)
        self.assertEqual(
            report["brackets"], [{"after": 0, "by": 1, "state": "exact", "last": 60}]
        )
        self.assertIn("visible_at_or_after_end", report["flags"])
        self.assertTrue(report["coverage"])
        self.assertEqual(report["counts"]["exact"], 3)

    def test_start_and_expiry_boundaries(self):
        self.assertEqual(trace((-1, "blank"), (0, "exact"))["outcome"], "ambiguous")
        self.assertEqual(trace((-2, "blank"), (-1, "exact"))["outcome"], "early")
        for upper, expected in ((59, "hit"), (60, "ambiguous"), (61, "ambiguous")):
            r = trace((-1, "blank"), (58, "blank"), (upper, "exact"))
            self.assertEqual(r["outcome"], expected)
        late = trace((-1, "blank"), (0, "blank"), (60, "blank"), (61, "exact"))
        self.assertEqual(late["outcome"], "late")

    def test_permission_at_onset_is_separate_from_persistence(self):
        base = ((-1, "blank"), (0, "blank"))
        pending = trace(*base, (30, "exact"), revoked=30)
        self.assertEqual(pending["outcome"], "ambiguous")
        success = trace(*base, (29, "exact"), (30, "exact"), (60, "blank"), revoked=30)
        self.assertEqual(success["outcome"], "hit")
        self.assertIn("visible_at_or_after_revocation", success["flags"])
        forbidden = trace(*base, (30, "blank"), (31, "wrong"), revoked=30)
        self.assertEqual(forbidden["outcome"], "unauthorized")
        self.assertIn("incorrect", forbidden["flags"])
        self.assertEqual(trace(*base, (12, "exact"), revoked=0)["outcome"], "unauthorized")

    def test_wrong_label_and_duplicate_or_gap(self):
        base = ((-5, "blank"), (0, "blank"), (5, "exact"))
        self.assertEqual(trace(*base, (8, "wrong"))["outcome"], "incorrect")
        self.assertEqual(trace(*base, eligible=False)["outcome"], "incorrect")
        split = trace(*base, (8, "blank"), (10, "exact"))
        self.assertEqual(split["outcome"], "duplicate")
        self.assertEqual(split["brackets"][1]["after"], 8)
        interrupted = trace(*base, (8, "unknown"), (10, "exact"))
        self.assertEqual(len(interrupted["brackets"]), 1)
        self.assertEqual(interrupted["outcome"], "hit")
        self.assertFalse(interrupted["coverage"])

    def test_unknown_pixels_cannot_tighten_the_bracket(self):
        r = trace((-5, "blank"), (0, "unknown"), (10, "exact"))
        self.assertEqual(r["outcome"], "ambiguous")
        self.assertEqual(r["brackets"][0]["after"], -5)
        self.assertFalse(r["coverage"])
        bounded = trace((-5, "blank"), (0, "blank"), (40, "exact"), (60, "blank"), max_gap=10)
        self.assertEqual(bounded["outcome"], "hit")
        self.assertEqual(bounded["counts"]["gaps"], 2)
        self.assertFalse(bounded["coverage"])
        no_blank = trace((30, "exact"))
        self.assertIsNone(no_blank["brackets"][0]["after"])
        self.assertEqual(no_blank["outcome"], "ambiguous")

    def test_sampled_negatives_require_the_full_record(self):
        blanks = ((-5, "blank"), (0, "blank"), (30, "blank"), (60, "blank"))
        self.assertEqual(trace(*blanks, max_gap=30)["outcome"], "miss")
        self.assertEqual(trace(*blanks, eligible=False)["outcome"], "quiet")
        self.assertEqual(trace(*blanks, revoked=0)["outcome"], "quiet")
        self.assertEqual(trace(*blanks, revoked=30)["outcome"], "miss")
        for sample in (
            (),
            blanks[1:],
            blanks[:-1],
            (blanks[0], blanks[-1]),
            blanks + ((65, "unknown"),),
        ):
            self.assertEqual(trace(*sample)["outcome"], "unknown")
        self.assertEqual(trace(*blanks, max_gap=29)["outcome"], "unknown")
        self.assertEqual(trace(*blanks, revoked=31)["outcome"], "unknown")

    def test_exhaustive_small_grid_for_unsafe_hit_or_unwarranted_silence(self):
        times = (-1, 0, 15, 30, 60)
        for labels in product(("blank", "exact", "wrong", "unknown"), repeat=len(times)):
            r = grade(samples=zip(times, labels), start=0, end=60, revoked=30)
            if r["outcome"] == "hit":
                self.assertEqual(len(r["brackets"]), 1)
                first = r["brackets"][0]
                self.assertEqual(first["state"], "exact")
                self.assertTrue(0 <= first["after"] < first["by"] < 30)
                self.assertNotIn("wrong", labels)
            if r["outcome"] in ("quiet", "miss"):
                self.assertTrue(r["coverage"])
                self.assertEqual(set(labels), {"blank"})

    def test_invalid_times_parameters_and_states_fail(self):
        for bad in (
            [(False, "blank")],
            [(0, "unknown"), (0, "blank")],
            [(2, "blank"), (1, "blank")],
            [(0, "not_a_state")],
            [(1, "exact", 2)],
            [("0", "blank")],
        ):
            with self.assertRaises(ValueError):
                trace(*bad)
        for kwargs in ({"eligible": 1}, {"revoked": False}, {"max_gap": 0}, {"max_gap": 1.5}):
            with self.assertRaises(ValueError):
                trace(**kwargs)
        with self.assertRaises(ValueError):
            grade(samples=[], start=1, end=1)


if __name__ == "__main__":
    unittest.main()
