"""Independent identities for the published aggregate, with no source IDs."""

import unittest

from optional import switch_history as s


class SwitchHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retailers = s.verified()["sellers"]

    def test_full_panel_and_coverage(self):
        for record in self.retailers.values():
            edits = record["edits"]
            self.assertGreaterEqual(
                sum(edits["fields"].values()), edits["totals"]["changed"]
            )
            visits = record["visits"]
            self.assertEqual(set(visits), {"1", "3", "7"})
            prev = edits["totals"]["active"]
            for day in ("1", "3", "7"):
                row = visits[day]
                c = row["counts"]
                self.assertLess(c["active"], prev)
                prev = c["active"]
                self.assertLessEqual(
                    c["sameReturn"] - c["branchReturn"], c["missingB"] - c["branchGap"]
                )
                self.assertEqual(row["requested"]["refresh"], c["active"])
                self.assertEqual(row["exclusive"]["refresh"]["lookups"], c["judged"])
                self.assertEqual(row["priced"]["refresh"]["lookups"], c["priced"])

    def test_due_by_visit_catches_every_extension_rescued_by_full_refresh(self):
        for seller in self.retailers.values():
            for row in seller["visits"].values():
                for mode in ("exclusive", "inclusive", "priced"):
                    data = row[mode]
                    self.assertEqual(data["keep"]["lookups"], 0)
                    self.assertEqual(data["keep"]["gain"], 0)
                    self.assertEqual(data["byVisit"]["gain"], data["refresh"]["gain"])
                    self.assertLessEqual(
                        data["refresh"]["gain"], row["counts"]["later"]
                    )
                    self.assertLessEqual(
                        data["refresh"]["loss"], row["counts"]["earlier"]
                    )

    def test_including_last_day_never_shrinks_positive_reference_set(self):
        for seller in self.retailers.values():
            for row in seller["visits"].values():
                for mode in s.METHODS:
                    a, b = row["exclusive"][mode], row["inclusive"][mode]
                    self.assertLessEqual(a["hits"], b["hits"])
                    self.assertLessEqual(
                        a["hits"] + a["missed"], b["hits"] + b["missed"]
                    )
                    self.assertEqual(a["lookups"], b["lookups"])
