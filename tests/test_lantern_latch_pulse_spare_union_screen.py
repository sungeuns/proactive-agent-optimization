"""Checks for semantic decisions and measured same-body display outcomes."""

import unittest

from optional import lantern_latch_pulse_spare_union_screen as screen


class UnionTrialTest(unittest.TestCase):
    def test_saved_price_or_last_step_proves_a_new_crossing(self):
        def board(value):
            return dict(zip(screen.run.SKUS, (value, 102000), strict=True))

        for prices, saved, pair in (
            ((102000, 99000, 98000), True, False),
            ((99000, 102000, 99000), False, True),
            ((102000, 102000, 99000), True, True),
            ((99000, 99000, 98000), False, False),
        ):
            tables = list(map(board, prices))
            got = {k: len(screen.pending(tables, k, 1)) for k in screen.ARMS}
            self.assertEqual(got["current_html"], int(saved))
            self.assertEqual(got["pair_int"], int(pair))
            self.assertEqual(got["union_int"], int(saved or pair))
            self.assertEqual(got["tail4"], int(saved or pair))

    def test_credited_only_when_visible_before_original_deadline(self):
        doc = screen.read()
        report = screen.grade(doc)
        self.assertEqual(
            (report["states"], report["carts"], report["blackouts"]), (40, 48, 8)
        )
        arms = report["arms"]
        for name, total, exact in (
            ("current_html", 9, 6),
            ("pair_int", 9, 9),
            ("union_int", 12, 9),
            ("tail4", 12, 12),
        ):
            row = arms[name]
            self.assertEqual((row["eligible"], row["reachable"]), (14, 12))
            self.assertEqual(
                (row["original_deadline"], row["correct_start"]), (total, exact)
            )
            self.assertEqual((row["silent"], row["controls"]), (31, 31))
            for key in ("unknown", "duplicates", "late", "unwanted", "short", "wrong"):
                self.assertEqual(row[key], 0)
        self.assertEqual(arms["pair_int"]["body"], arms["union_int"]["body"])
        for k in ("pair_int", "current_html"):
            self.assertEqual(
                report["paired"][k],
                {"both": 9, "only_union": 3, "only_control": 0, "neither": 2},
            )
        self.assertEqual(report["paired"]["tail4"]["both"], 12)
        final = doc["cases"][0]["steps"][-1]
        for sample in final["screens"]["union_int"]["samples"]:
            sample[1] = "blank"
        self.assertEqual(
            screen.grade(doc)["arms"]["union_int"]["original_deadline"], 11
        )

    def test_mismatched_bodies_refused(self):
        doc = screen.read()
        doc["cases"][4]["steps"][-1]["wire"]["union_int"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            screen.grade(doc)
