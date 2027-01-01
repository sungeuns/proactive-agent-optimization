"""No build tools, credentials, sockets or live customer accounts required."""

import copy
import unittest

from optional import lantern_tag_reader as tag


class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc = tag.verify()
        cls.result = doc["evidence"]
        cls.scores = doc["scores"]

    def test_registration_and_monitor(self):
        raw = self.scores["span"]
        self.assertEqual(raw["initial_articles"], 0)
        self.assertEqual(raw["new_after_registration"], 0)
        self.assertEqual(raw["observed_fee_changes"], 7)
        fixed = self.scores["fixed"]
        self.assertEqual(fixed["initial_articles"], 1)
        self.assertEqual(fixed["new_after_registration"], 0)
        self.assertEqual(self.result["runs"]["fixed"][-1]["Stored"][0][1], "3,000원")

    def test_url_history(self):
        a = self.scores["amount"]
        self.assertEqual(a["changed_revisions"], [2, 4, 9])
        self.assertEqual(a["missed"], [5, 6, 7, 10])
        self.assertEqual(a["qualifying_changes"], [2])
        self.assertEqual(self.scores["render"]["extra"], 3)
        self.assertEqual(self.scores["revision"]["extra"], 0)

    def test_precedence(self):
        self.assertEqual(self.result["runs"]["site_feed"][-1]["Source"], "rss")
        self.assertEqual(self.scores["site_feed"]["changed_revisions"], [])
        self.assertEqual(
            self.scores["direct"]["changed_revisions"], [2, 4, 5, 6, 7, 9, 10]
        )
        self.assertEqual(self.scores["direct"]["qualifying_changes"], [2, 6, 10])
        self.assertEqual(self.scores["revision"]["requests"], 110)
        self.assertEqual(self.scores["direct"]["requests"], 11)

    def test_unattended_history(self):
        self.assertEqual(self.scores["span_skip"]["observed_fee_changes"], 1)
        for name, observed, older in [
            ("revision_skip", 3, 0),
            ("history_skip", 7, 4),
            ("direct_one_skip", 3, 0),
            ("direct_two_skip", 6, 3),
            ("direct_three_skip", 7, 4),
        ]:
            c = self.scores[name]
            self.assertEqual(c["already_replaced"], older)
            self.assertEqual(len(c["changed_revisions"]), observed)
            self.assertEqual(observed - older, 3)

    def test_threshold(self):
        c = self.result["controls"]
        for k in ("free", "qualified", "above_minimum", "other_first"):
            self.assertEqual(c[k], "0")
        for k in (
            "under_minimum",
            "bad_threshold",
            "double_unit",
            "hidden",
            "member",
            "pickup",
        ):
            self.assertEqual(c[k], "hold")
        self.assertEqual(c["paid"], "3000")

    def test_holds(self):
        c = self.result["controls"]
        for k in (
            "conflict",
            "same_twice",
            "missing",
            "wrong_item",
            "display_free",
            "attr_free",
            "attr_missing",
            "bad_amount",
            "negative",
            "leading_zero",
            "outside",
        ):
            self.assertEqual(c[k], "hold")
        self.assertEqual(list(c.values()).count("hold"), 17)

    def test_cannot_tell(self):
        c = self.result["controls"]
        pages = tag.data()["Controls"]
        self.assertEqual(pages["stale"], pages["free"])
        self.assertEqual(c["stale"], "0")
        self.assertEqual(c["css_hidden"], "0")

    def test_changed_receipts(self):
        for field, bad in [
            ("Source", "rss"),
            ("Added", 0),
            ("Found", True),
            ("Amount", "0"),
            ("Requests", [tag.PAGE]),
            ("Bytes", 1),
            ("Stored", []),
        ]:
            altered = copy.deepcopy(self.result)
            altered["runs"]["revision"][2][field] = bad
            with self.assertRaises(ValueError):
                tag.package(altered)

    def test_changed_controls(self):
        altered = copy.deepcopy(self.result)
        altered["controls"]["stale"] = "hold"
        with self.assertRaises(ValueError):
            tag.package(altered)


if __name__ == "__main__":
    unittest.main()
