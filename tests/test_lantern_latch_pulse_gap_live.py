"""Matched publisher inputs, durable reviews, receipts and pixel-only scoring."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_live as live

run = live.run
A, B = live.SKUS


class LiveTest(unittest.TestCase):
    def test_strict_visible_events_require_a_complete_chain(self):
        start = 1735689600000
        end = start + 2000
        opening = {A: 99000, B: 102000}
        rows = [(start + 1000, A, 99000, 110000), (end, A, 110000, 99000)]
        page = run.html(opening, rows)
        self.assertIn("110,000원", page.decode())
        self.assertEqual(
            run.read_events(page, 2, start, end, opening),
            (opening, {A: 110000, B: 102000}),
        )
        for changes in (
            rows[:-1],
            rows[::-1],
            [rows[0], (end, A, 105000, 99000)],
            [rows[0], (start + 1000, A, 110000, 99000)],
            [(start, A, 99000, 110000), rows[1]],
            [rows[0], (end + 1000, A, 110000, 99000)],
        ):
            with self.assertRaises(ValueError):
                run.read_events(run.html(opening, changes), 2, start, end, opening)
        with self.assertRaises(ValueError):
            run.read_events(page + b"?", 2, start, end, opening)

    def test_real_issuer_and_private_device_keep_review_distinct_from_delivery(self):
        start = 1735689600000
        opening = {A: 99000, B: 102000}
        mid = {A: 124000, B: 124000}
        tables = [(start, opening), (start + 1000, mid), (start + 2000, opening)]
        for name, blocked, expected in (
            ("restart", False, [A]),
            ("truncated", True, []),
            ("omitted", False, []),
        ):
            meta, wire = run.publish(name, tables)
            self.assertEqual(wire["full"] == wire["events"], name == "restart")
            with TemporaryDirectory() as folder:
                path = Path(folder).resolve() / "host.db"
                run.register(path, "events", start, opening)
                reply = run.receive(
                    path, "events", 3, start + 2000, wire["events"], meta["count"]
                )
                self.assertEqual(reply["blocked"], blocked)
                saved = run.g.status(run.private(path))
                self.assertEqual(saved["through"], 1 if blocked else 3)
                self.assertEqual(list(saved["pending"]), expected)
                self.assertIs(saved["sent"], False)
                self.assertIs(saved["may_display"], False)
                self.assertIs(reply["saved"]["receipt"], bool(expected))
                if not blocked:
                    self.assertEqual(reply["duplicate"]["new"], [])
                    self.assertEqual(reply["review"]["new"], expected)
                    self.assertEqual(list(reply["host"]["pending"]), expected)
                # No host claim here. The pending batch must never be acknowledged.
                final = run.finish(path, "events", 3, wire["events"])
                self.assertNotIn("ack", final)
                self.assertEqual(final["saved"], reply["saved"])

    def test_actual_matched_arms_and_separate_diagnostics(self):
        doc = live.read()
        report = live.grade(doc)
        arms = report["arms"]
        self.assertEqual(len(report["cases"]), 15)
        self.assertEqual(
            (report["matched_carts"], report["diagnostic_carts"]), (98, 16)
        )
        self.assertLessEqual(report["max_gap_ms"], 100)
        self.assertGreaterEqual(report["visible_ms"][0], 420)
        for arm, row in arms.items():
            self.assertEqual((row["eligible"], row["controls"]), (5, 21))
            self.assertEqual(
                row["single"], 1 if arm == "current_html" else row["eligible"]
            )
            self.assertEqual(row["silent"], row["controls"])
            for key in (
                "unwanted",
                "duplicates",
                "unknown",
                "wrong",
                "late",
                "short",
                "blocked",
            ):
                self.assertEqual(row[key], 0)
            if arm in live.PRIVATE:
                self.assertEqual(row["duplicates_checked"], 13)
                self.assertEqual(row["acks"], row["notifications"])
        self.assertEqual(arms["full"]["body"], arms["events"]["body"])
        self.assertEqual(
            [arms[arm]["source_bytes"] for arm in live.PRIVATE], [5861, 6852]
        )
        self.assertLess(arms["event_html"]["body"], arms["events"]["body"])
        for name in ("stock", "withdraw", "expired", "denied", "price"):
            for row in report["cases"][name].values():
                self.assertEqual(row["silent"], 2)
        diagnostics = report["diagnostics"]
        self.assertEqual(diagnostics["full"]["single"], 2)
        for arm in ("event_html", "events"):
            self.assertEqual(diagnostics[arm]["blocked"], 1)
            self.assertEqual(diagnostics[arm]["missed"], 2)
            self.assertEqual(report["cases"]["truncated"][arm]["requests"], 0)
            self.assertEqual(report["cases"]["omitted"][arm]["blocked"], 0)

    def test_pixel_loss_is_a_miss_even_with_committed_acknowledgment(self):
        doc = live.read()
        for sample in doc["cases"][3]["screens"]["events"]["samples"]:
            sample[1] = "blank"
        changed = live.grade(doc)["cases"]["restart"]["events"]
        self.assertEqual(
            (changed["acks"], changed["single"], changed["missed"]), (1, 0, 1)
        )

    def test_damaged_evidence_or_state_rejected(self):
        doc = live.read()
        for keys, bad in (
            (("middle", A, 1, "total"), 99000),
            (("publisher", "journal", "sha256"), "0" * 64),
            (("sync", "events", "review", "may_display"), True),
            (("sync", "events", "saved", "pending"), {}),
            (("finish", "events", 1, "ack", "receipt"), True),
            (("finish", "events", 1, "replay", "new"), [A]),
        ):
            altered = deepcopy(doc)
            record = altered["cases"][3]
            for key in keys[:-1]:
                record = record[key]
            record[keys[-1]] = bad
            with self.assertRaises(ValueError):
                live.grade(altered)
