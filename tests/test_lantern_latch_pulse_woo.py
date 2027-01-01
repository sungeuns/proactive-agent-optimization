"""Verify store identity, retention, cart evidence and expiry on the WP-CLI sample."""

import re
import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_woo_trial as trial

A, B = trial.SKUS


class Window(unittest.TestCase):
    def test_a_new_timestamp_still_uses_a_publication_slot(self):
        low, high = [
            dict(zip(trial.SKUS, v, strict=True)) for v in (trial.LOW, trial.HIGH)
        ]
        for n in (33, 34, 40):
            boards = [low, high] + [low] * (n - 2)
            times = [i * 1000 for i in range(1, n + 1)]
            summary = trial.normal_window(boards, times)
            self.assertEqual(
                summary, {"after": 1, "through": n, "retained": 32, "refused": n > 33}
            )
            self.assertEqual(trial.screen.pending(boards, current=True), {})
            self.assertEqual(set(trial.screen.pending(boards)), set(trial.SKUS))
        self.assertEqual(trial.screen.pending(boards[-33:]), {})
        self.assertEqual(trial.screen.pending([low] * 40), {})


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()
        cls.report = trial.grade(cls.doc)

    def test_forty_exports_preserve_two_reentries_as_three_revisions(self):
        r = self.report
        self.assertEqual(
            (r["observations"], r["edits"], r["revisions"], r["heartbeats"]),
            (40, 3, 3, 37),
        )
        self.assertGreaterEqual(r["elapsed_ms"], 39000)
        self.assertEqual(
            (r["current"], r["tail"], r["full"], r["recovered"]), (0, 0, 2, 2)
        )
        self.assertEqual(r["retained"], 32)
        self.assertTrue(self.doc["window"]["refused"])
        self.assertEqual(
            self.doc["follow"][1]["pending"],
            {
                A: {"origin": 3, "through": 3, "total": 99000},
                B: {"origin": 3, "through": 3, "total": 98000},
            },
        )
        self.assertEqual(
            (r["carts"], r["notifications"], r["single"], r["shared_appearances"]),
            (2, 1, 2, 2),
        )
        for metric in (
            "duplicates",
            "wrong",
            "late",
            "short",
            "missed",
            "unknown_frames",
        ):
            self.assertEqual(r[metric], 0)
        self.assertLessEqual(r["gap_ms"], 100)
        self.assertGreaterEqual(r["visible_ms"][0], 420)

    def test_callback_acceptance_does_not_prove_screen_exposure(self):
        copy = deepcopy(self.doc)
        for s in copy["screen"]["samples"]:
            s[1] = "blank"
        r = trial.grade(copy)
        self.assertEqual((r["notifications"], r["missed"], r["single"]), (1, 2, 0))
        self.assertFalse(r["visible_ms"])

    def corrupt(self, path, value):
        doc = deepcopy(self.doc)
        parent = doc
        for k in path[:-1]:
            parent = parent[k]
        parent[path[-1]] = value
        with self.subTest(path=path), self.assertRaises(ValueError):
            trial.grade(doc)

    def test_twenty_fifth_export_must_match_actual_merchant_and_price(self):
        source = self.doc["rows"][24]["export"][1]
        for replacement in (
            re.sub(r"WC-[0-9]+", "WC-99999999", source, count=1),
            source.replace("95000 KRW", "95500 KRW", 1),
            source.replace("KR:::4000 KRW", "KR:::3900 KRW", 1),
            source.replace("in_stock", "out_of_stock", 1),
            source.replace(A, "wrong", 1),
            source.replace("120000 KRW", "119999 KRW", 1),
            self.doc["rows"][23]["export"][1],
        ):
            self.assertNotEqual(replacement, source)
            self.corrupt(("rows", 24, "export", 1), replacement)

    def test_edit_deadlines_observation_times_and_private_state_are_reconciled(self):
        for path, value in (
            (("sources",), {}),
            (("after", "orders"), 1),
            (("approved_until",), 1),
            (("approved_until",), self.doc["approved_until"] + 600),
            (("rows", 0, "edit", 1, "totals", 1), 102000),
            (("rows", 1, "edit", 1, "until"), 1),
            (("rows", 2, "capture", 1, "through"), 2),
            (("rows", 3, "capture", 1, "status"), "changed"),
            (("rows", 4, "normal", 1), 3),
            (("rows", 39, "export", 0), 0),
            (("rows", 39, "capture", 1, "observed"), 0),
            (("window", "refused"), False),
            (("window", "retained"), 33),
            (("enroll", 1, "through"), 2),
            (("follow", 1, "pending", A, "origin"), 40),
            (("follow", 1, "pending", B, "total"), 99000),
        ):
            self.corrupt(path, value)

    def test_unevidenced_carts_retries_and_screen_requests_cannot_pass(self):
        for path, value in (
            (("carts",), {}),
            (("carts", A, 1, "fee"), 0),
            (("carts", B, 1, "until"), 0),
            (("carts", B, 1, "currency"), "USD"),
            (("carts", A, 1, "quantity"), True),
            (("first", 1, "status"), "held"),
            (("first", 1, "cards"), []),
            (("retry", 0), 0),
            (("retry", 1, "status"), "accepted"),
            (("notify", 0, "key"), "other"),
            (("notify", 0, "id"), False),
            (("samples",), []),
        ):
            self.corrupt(("screen",) + path, value)
