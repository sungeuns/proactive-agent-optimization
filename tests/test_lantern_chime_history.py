"""Check observed calendar replay independently of the unbundled archives."""

import unittest

from optional import lantern_chime_history as h


class CalendarHistory(unittest.TestCase):
    def run_case(self, mode, views):
        return h.play(
            list(range(1, len(views) + 1)), views, list(range(len(views))), mode
        )

    def test_revise_twice_and_revert(self):
        # Hypothetical future edits, absent in the research cohort.
        v = [[6, 10, 1], [5, 10, 1], [4, 10, 1], [4, 10, 1], [6, 10, 1], [6, 10, 1]]
        self.assertEqual(self.run_case("latest", v), ([3], 3))
        self.assertEqual(self.run_case("initial", v), ([5], 5))
        self.assertEqual(self.run_case("eager", v), ([1, 2], None))

    def test_missing_branch_and_reappearance(self):
        v = [[2, 10, 1], [-1, 0, 0], [-1, 0, 0], [2, 10, 1]]
        self.assertEqual(self.run_case("initial", v), ([1, 2], None))
        self.assertEqual(self.run_case("branch", v), ([3], 3))
        self.assertEqual(self.run_case("discard", v), ([], None))

    def test_signal_has_no_direct_price_authority(self):
        v = [[2, 8, 1], [-2, 0, 0], [0, 0, 0], [2, 8, 0]]
        self.assertEqual(self.run_case("id", v), ([1, 3], 3))
        self.assertEqual(self.run_case("pause", v), ([3], 3))
        self.assertEqual(self.run_case("pause_lag", v), ([1], None))

    def test_closing_is_exclusive(self):
        self.assertFalse(h.active(8, [2, 8, 1]))
        self.assertTrue(h.active(2, [2, 8, 0]))
        self.assertFalse(h.active(2, [-1, 0, 0]))

    def test_counts_and_upper_bounds(self):
        d = h.verify()
        self.assertEqual(len(d["files"]), 17)
        self.assertEqual(sum(f[4] for f in d["files"]), 226659)
        self.assertEqual(sum(f[3] for f in d["files"]), 527467266)
        for row in d["metrics"].values():
            for v in row["policies"].values():
                self.assertLessEqual(v["reads"], 2 * row["counts"]["enrolled"])
                self.assertLessEqual(v["found"], row["counts"]["available"])
                self.assertEqual(
                    v["found"] - v["gained"] + v["lost"],
                    row["policies"]["initial"]["found"],
                )
        m = d["metrics"]["dense"]
        self.assertEqual(m["counts"]["on_due"], 126)
        self.assertEqual(m["policies"]["id"]["found"], 137)
        self.assertEqual(m["policies"]["delay2"]["found"], 0)
        self.assertEqual(m["policies"]["delay2branch"]["found"], 126)
        self.assertTrue(
            all(
                r[10 - i][0] == r[11 - i][0] == -1
                for i, r, _ in d["groups"]["dense"]["patterns"]
            )
        )

    def test_corrupted_evidence(self):
        d = h.verify()
        d["groups"]["dense"]["patterns"][0][-1] = 0
        with self.assertRaises(ValueError):
            h.evaluate(d)
