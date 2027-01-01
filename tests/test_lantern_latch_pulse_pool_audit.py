"""Independent suffix records and separate timing versus occurrence measures."""

import unittest

from optional import lantern_latch_pulse_pool_audit as audit


class IndependentPool(unittest.TestCase):
    def test_ties_use_item_index_after_the_time(self):
        block = [[10, 9, 8, 7], [10, 9, 8, 7], [8, 8, 8, 8]]
        self.assertEqual(
            audit.reconstruct(block, False, 2),
            ([[3, 2], [3, 2], [3]], [1, 1, -1], 5),
        )
        self.assertEqual(
            audit.reconstruct(block, True, 2),
            ([[3, 2], [3, 2, 1], [3]], [1, 0, -1], 6),
        )

    def test_eviction_is_final_when_later_changes_free_slots(self):
        records, cut, peak = audit.reconstruct([[100, 90, 80, 95]], True, 2)
        self.assertEqual((records, cut, peak), ([[3]], [0], 2))
        item = audit.inspect([100, 90, 80, 95], records[0], cut[0], 95, 1)
        self.assertTrue(item["eligible"] and item["missed"] and item["unknown"])
        self.assertTrue(item["current_only"] and item["with_fallback"])
        self.assertFalse(item["exact"] or item["reentry"])

    def test_unchanged_endpoints_cannot_prove_or_disprove_reentry(self):
        for row, expected in (([90, 100, 90], True), ([90, 91, 90], False)):
            records, cut, _ = audit.reconstruct([row], False, 1)
            item = audit.inspect(row, records[0], cut[0], 95, 1)
            self.assertTrue(item["unknown"])
            self.assertEqual(item["missed_reentry"], expected)
            self.assertFalse(item["current_only"] or item["with_fallback"])

    def test_only_the_latest_active_run_qualifies(self):
        row = [110, 80, 100, 95, 95]
        result = audit.inspect(row, [4, 2, 0], -1, 95, 2)
        self.assertTrue(result["reentry"] and result["exact"])
        self.assertFalse(result["current_only"])
        self.assertFalse(audit.inspect(row, [4, 2, 0], -1, 95, 4)["eligible"])
        self.assertFalse(audit.inspect(row[:3], [2, 0], -1, 95, 1)["eligible"])
        with self.assertRaises(ValueError):
            audit.inspect(row, [4, 0], -1, 95, 1)

    def test_primary_reference_and_derived_fallback_need_no_raw_files(self):
        summary = audit.report()
        self.assertFalse(summary["replayed"])
        for method, exact, known in (("fixed", 8636, 9066), ("shared", 9134, 9136)):
            row = summary["total"][method]
            self.assertEqual((row["groups"], row["cases"]), (4059, 40590))
            self.assertEqual((row["eligible"], row["current_only"]), (9137, 7742))
            self.assertEqual((row["exact"], row["with_fallback"]), (exact, known))
