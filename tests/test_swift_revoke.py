"""Replay the in-memory adapter's observations without opening a database."""

import copy
import unittest

from optional import swift_revoke as trial


class Revoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = trial.report()
        cls.rows = cls.data["cases"]

    def test_same_cart_and_request_budget(self):
        rows = self.rows
        self.assertEqual(len(rows), 11)
        self.assertEqual(
            self.data["regular_reads"] + sum(len(r["http"]) for r in rows.values()), 44
        )
        for r in rows.values():
            self.assertEqual(r["candidate"], 100000)
            self.assertFalse(r["duplicate"])
            self.assertLessEqual(r["events"].count("send"), 1)
            self.assertLessEqual(r["events"].count("close"), 1)
        self.assertTrue(rows["control"]["open"])

    def test_pairs_differ_only_by_signal_and_display(self):
        for when in ("reply", "visible"):
            for op in ("plus_one", "reset"):
                with self.subTest(when=when, op=op):
                    a = self.rows[f"{when}_{op}_receive"]
                    b = self.rows[f"{when}_{op}_drop"]
                    for key in (
                        "candidate",
                        "saved_unit",
                        "update_hooks",
                        "active_hints",
                        "http",
                    ):
                        self.assertEqual(a[key], b[key])
                    self.assertEqual(a["active_hints"], int(op == "plus_one"))
                    self.assertGreater(a["saved_unit"] + 2500, a["candidate"])
                    self.assertFalse(a["open"])
                    self.assertTrue(b["open"])
                    self.assertEqual(a["shown"], when == "visible")
                    self.assertEqual("close" in a["events"], when == "visible")
                    self.assertTrue(b["shown"])
                    for row in (a, b):
                        self.assertEqual(
                            row["events"].index("save")
                            < row["events"].index("candidate"),
                            when == "reply",
                        )

    def test_user_cancel_after_candidate_or_after_display(self):
        self.assertEqual(
            self.rows["reply_stop"]["events"],
            ["reply", "candidate", "stop", "invalidate"],
        )
        self.assertEqual(
            self.rows["visible_stop"]["events"],
            ["reply", "candidate", "send", "stop", "invalidate", "close"],
        )

    def test_preserve_failures_and_evidence(self):
        for name, key, value in (
            ("reply_plus_one_drop", "open", False),
            ("visible_reset_receive", "active_hints", 1),
            ("reply_reset_receive", "events", ["candidate"]),
            ("control", "duplicate", True),
            ("visible_plus_one_receive", "update_hooks", True),
            ("control", "token", "excluded"),
        ):
            record = copy.deepcopy(self.data)
            record["cases"][name][key] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                trial.audit(record)
