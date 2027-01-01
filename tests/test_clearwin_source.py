"""Day and assignment boundaries for the original-free support study."""

import hashlib
import json
import unittest

from optional import clearwin_source as c
from tools.sale_times import Invalid


class Clearwin(unittest.TestCase):
    def test_competitors_have_their_own_days(self):
        cells, spans, possible, ranks = c.catalogue(
            [("a", 1, 2, 1, []), ("b", 2, 3, 2, []), ("c", 2, 4, 4, [])]
        )
        self.assertEqual(possible, 0)
        self.assertEqual(c.partitions(spans)[1], 0)
        row, *_ = c.observe(cells, possible, ranks, False)
        self.assertEqual(row["any_pair"], 3)
        self.assertEqual(row["today"], 0)

    def test_assignment_union_and_use_cutoff(self):
        cells, spans, _, _ = c.catalogue(
            [("a", 1, 2, 1, [(1, 1)]), ("a", 2, 2, 3, []), ("a", 4, 4, 4, [])]
        )
        self.assertEqual(len(set(spans.values())), 2)
        self.assertEqual(c.available(cells[1], 1, True)["a"], 1)
        self.assertEqual(c.available(cells[1], 2, True)["a"], 0)
        self.assertEqual(c.available(cells[2], 2, True)["a"], 3)

    def test_hidden_really_is_eligible(self):
        cells, spans, *_ = c.catalogue(
            [("a", 1, 2, 1, []), ("b", 1, 2, 1, []), ("c", 1, 2, 2, [])]
        )
        row = c.static_check(cells, spans, False)
        self.assertEqual(row["hidden_available"], 2)
        self.assertEqual(row["other_group"], 0)
        self.assertEqual(row["max_omitted_here"], 1)

    def test_later_block_only_with_separate_omission(self):
        cells, spans, possible, ranks = c.catalogue(
            [
                ("a", 1, 1, 1, []),
                ("b", 7, 7, 2, []),
                ("c", 7, 7, 2, []),
                ("d", 20, 20, 4, []),
                ("e", 20, 20, 4, []),
                ("f", 20, 20, 4, []),
            ]
        )
        self.assertEqual(c.partitions(spans)[1], 1)
        counts, blocked, after = c.observe(cells, possible, ranks, True)
        self.assertEqual((blocked, after), (0, 1))
        self.assertEqual(counts["later_only"], 1)
        self.assertEqual(counts["reach_later_only"], 1)
        self.assertEqual(counts["later_same_codes"], 0)

    def test_two_alternatives_and_held_rows(self):
        cells, spans, *_ = c.catalogue(
            [
                ("a", 1, 1, 1, []),
                ("b", 1, 1, 1, []),
                ("c", 1, 1, 2, []),
                ("d", 1, 1, 2, []),
            ]
        )
        r = c.static_check(cells, spans, False)
        self.assertEqual(r["both_available"], 2)
        self.assertEqual(r["other_group"], 2)

    def test_saved_independent_counts(self):
        raw = c.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), c.PIN)
        report = c.verify(json.loads(raw))
        self.assertEqual(report["identity"]["excess_min"], 35)
        report["panels"]["within"]["assigned"]["pair_worst"] += 1
        with self.assertRaises(Invalid):
            c.verify(report)
