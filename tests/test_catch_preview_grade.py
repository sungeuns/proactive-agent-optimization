"""Offline fault ledger, matched format controls and independent pixel checks."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import catch_preview as audit
from tools import lantern_latch_pulse_gap_window_overlap_run as client
from tools import offerwatch_catch_inbox as inbox

CURRENT = {"direct", "no_ack"}
HISTORY = CURRENT | {"hidden", "hidden_no_ack"}
RECOVERED = {"read_crash", "quote_crash"}
EXPECTED = {
    "early_html": CURRENT,
    "early_json": CURRENT,
    "early_table": HISTORY,
    "early_run": HISTORY,
    "late_html": CURRENT | RECOVERED,
    "late_json": CURRENT | RECOVERED,
    "late_table": HISTORY | RECOVERED | {"hidden_crash"},
    "late_run": HISTORY | RECOVERED | {"hidden_crash"},
}


class PreviewGrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(audit.run, "measure", side_effect=AssertionError),
            patch.object(client, "publish", side_effect=AssertionError),
            patch.object(client, "decide", side_effect=AssertionError),
            patch.object(inbox, "handle", side_effect=AssertionError),
            patch.object(audit.run.preview, "claim", side_effect=AssertionError),
            patch.object(audit.run.preview, "peek", side_effect=AssertionError),
        ):
            cls.doc = audit.read()
            cls.report = audit.grade(cls.doc)
        cls.rows = {row["case"]: row for row in cls.doc["cases"]}

    def test_restarts_and_confirmations_by_price_evidence(self):
        self.assertEqual(self.report["carts"], 148)
        self.assertEqual(self.report["panels"], sum(map(len, EXPECTED.values())))
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["before"]["orders"], 0)
        self.assertEqual(set(self.report["methods"]), set(EXPECTED))
        for arm, want in EXPECTED.items():
            stats = self.report["methods"][arm]
            history = arm.endswith(("_table", "_run"))
            self.assertEqual(stats["eligible"], 8)
            self.assertEqual(stats["crossings"], 11)
            self.assertEqual(stats["before_crash"], 4 if history else 3)
            self.assertEqual(stats["recovered"], len(want - HISTORY))
            self.assertEqual(stats["shown"], len(want))
            self.assertEqual(stats["timely"], len(want))
            self.assertEqual(stats["entry_5s"], len(want))
            self.assertEqual(stats["unwanted"], 0)
            self.assertLessEqual(stats["gap_ms"], 100)
            fmt = arm.split("_")[-1]
            bodies = [
                r["steps"][2]["visit"]["public"][1][fmt] for r in self.rows.values()
            ]
            self.assertEqual(stats["bytes"], sum(len(b.encode()) for b in bodies))
            for name, cases in self.report["cases"].items():
                result = cases[arm]
                with self.subTest(arm=arm, case=name):
                    self.assertEqual(result["timely"], name in want)
                    if name in want:
                        self.assertEqual(result["total"], 99000)
                        self.assertEqual(result["tick"], 2)
                        self.assertGreaterEqual(result["ms"], 3000)
                        self.assertGreater(result["margin_ms"], 0)
                        self.assertLess(result["cleared_from_entry_ms"], 5000)
                    else:
                        self.assertIsNone(result["tick"])
                        reason = {
                            "shipping": "cart",
                            "withdrawn": "withdrawn",
                            "late": "late",
                        }
                        self.assertEqual(
                            result["status"], ["empty", reason.get(name, "empty")]
                        )

    def test_html_and_json_with_equal_evidence_agree(self):
        for tail in product((99000, 100000, 120000), repeat=3):
            tables = [(50 + i, {audit.SKU: p}) for i, p in enumerate(tail)]
            for arm in audit.ARMS:
                previous = (0, 1) if arm.endswith(("table", "run")) else (0,)
                over = [i for i in previous if tail[i] > 100000 >= tail[2]]
                ticket = audit.review(tables, arm)
                if over:
                    self.assertEqual(ticket["over_at"], 50 + max(over))
                    self.assertEqual(ticket["total"], tail[2])
                    self.assertEqual(ticket["observed"], 52)
                else:
                    self.assertIsNone(ticket)

    def test_fabricated_receipts_and_resurrected_tickets_are_rejected(self):
        for case, path, value in (
            ("direct", ("writes", "early_html", 1, "status"), "replay"),
            ("direct", ("readers", "late_html", 1, "ticket", "may_display"), True),
            ("read_crash", ("killed", 1), 0),
            ("read_crash", ("readers", "late_table", 1, "ticket"), None),
            ("hidden_crash", ("readers", "late_run", 1, "ticket", "over_at"), 1),
            ("quote_crash", ("prior_carts", audit.SKU, 1, "quantity"), 2),
            ("final_crash", ("after", "late_run", 1), "review"),
            ("no_ack", ("retry", "late_run", 1), "ready"),
            ("hidden_no_ack", ("retry", "early_table", 1), "review"),
            ("hidden", ("public", 1, "table"), "x"),
            ("direct", ("public", 1, "run"), "[]"),
            ("shipping", ("after", "late_json", 1), "empty"),
            ("withdrawn", ("consent",), True),
            ("withdrawn", ("after", "late_html", 1), "empty"),
            ("late", ("firm",), 9999999999999),
        ):
            row = self.rows[case]
            visit = deepcopy(row["steps"][-1]["visit"])
            dest = visit
            for key in path[:-1]:
                dest = dest[key]
            dest[path[-1]] = value
            amounts = dict(audit.run.CASES)[case]
            methods = {arm: Counter() for arm in audit.ARMS}
            with (
                self.subTest(case=case, path=path),
                patch.object(audit.prior, "ARMS", audit.ARMS),
                patch.dict(row["steps"][-1], visit=visit),
                self.assertRaises(ValueError),
            ):
                audit.ledger(row, 0, amounts, set(), methods)

    def test_receipt_without_pixels_or_wrong_amount_fails(self):
        samples = self.rows["direct"]["screens"]["early_html"]["samples"]
        i = next(i for i, (_, v, _) in enumerate(samples) if v == audit.SKU + "=99000")
        old = samples[i + 1][1]
        try:
            for label in ("blank", audit.SKU + "=98000"):
                samples[i + 1][1] = label
                with self.subTest(label=label), self.assertRaises(ValueError):
                    audit.grade(self.doc)
        finally:
            samples[i + 1][1] = old
