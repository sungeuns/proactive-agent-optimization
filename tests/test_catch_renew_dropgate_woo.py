"""Offline checks for changing cart terms and a separate merchant marker."""

import copy
import json
import subprocess
import sys
import unittest

from optional import catch_renew_dropgate_woo as api
from optional import catch_renew_dropgate_woo_check as study


class GateMarket(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.frozen()
        cls.summary = study.audit(cls.doc)
        cls.frames = cls.doc["steps"]

    def test_identical_visible_price_different_cost_or_stock(self):
        expected = [
            120000,
            100000,
            110000,
            110001,
            100000,
            None,
            100000,
            100000,
            None,
            None,
            120000,
            95000,
            95001,
            120000,
        ]
        for source in ("warm", "again", "cold"):
            self.assertEqual([r[source]["amount"] for r in self.frames], expected)
            self.assertEqual(
                [r[source]["status"] for r in self.frames],
                [201 if x else 400 for x in expected],
            )
            self.assertEqual(
                [r[source]["version"] for r in self.frames], list(range(1, 15))
            )
        self.assertEqual(len({r["read"]["html"] for r in self.frames[1:9]}), 1)
        self.assertEqual(len({r["read"]["html"] for r in self.frames[9:13]}), 1)
        self.assertEqual(sum(bool(r["edit"]["fee"]) for r in self.frames), 5)

    def test_notice_before_confirmation(self):
        self.assertEqual(self.summary["precheck_finished_before_edit"], 12)
        for lead, values in self.summary["lead_ms_seen"].items():
            self.assertEqual(len(values), 4)
            self.assertLessEqual(max(abs(x - lead) for x in values), 1)
        for i, r in enumerate(self.frames):
            self.assertIsNone(r["left"])
            if "note" in r:
                self.assertEqual(r["before"]["version"], i)
                self.assertEqual(
                    r["before"]["amount"], self.frames[i - 1]["cold"]["amount"]
                )
                self.assertEqual(r["note"]["version"], i + 1)
                self.assertLess(r["noticed"], r["edit"]["begin"])
            else:
                self.assertIsNone(r["edit"]["pending"])

    def test_unchanged_html_is_insufficient(self):
        groups = self.summary["replay"]
        for method, counts in [
            ("ttl_only", (10, 9, 4, 3)),
            ("same_html", (8, 7, 3, 2)),
            ("same_version", (0, 0, 0, 0)),
        ]:
            self.assertEqual(
                tuple(
                    groups[method][k]
                    for k in ("reused", "wrong", "wrong_alert", "missed")
                ),
                counts,
            )
        doc = copy.deepcopy(self.frames[1:3])
        doc[0]["warm"]["end"] = doc[1]["edit"]["end"] - 1000
        self.assertEqual(study.carry(doc)["ttl_only"]["reused"], 0)

    def test_overlapping_quotes(self):
        self.assertEqual(
            self.summary["race"],
            {
                "carts": 95,
                "overlap": 21,
                "unstable": 21,
                "uncertain_wrong_at_end": 8,
                "uncertain_false_at_end": 3,
                "previous": 60,
                "current": 14,
                "edits": 11,
            },
        )
        previous = self.doc["race"]["baseline"]
        for r in self.doc["race"]["steps"]:
            current = r["edit"]
            for quote in r["checks"]:
                overlap = max(quote["begin"], current["begin"]) < min(
                    quote["end"], current["end"]
                )
                self.assertEqual(quote["version"] is None, overlap)
                if overlap:
                    continue
                ref = previous if quote["end"] <= current["begin"] else current
                self.assertEqual(ref["version"], quote["version"])
                self.assertEqual(
                    quote["amount"], ref["price"] + ref["fee"] if ref["stock"] else None
                )
            previous = current

    def test_no_invalid_commands(self):
        for price, stock, fee, lead in [
            (94999, 0, 0, 0),
            (120001, 0, 0, 0),
            (100000, 2, 0, 0),
            (100000, True, 0, 0),
            (100000, 1, -1, 0),
            (100000, 1, 25001, 0),
            (100000, 1, 1, 76),
            (100000, 1, 0, -1),
            (100000, 1, 0, 5.5),
        ]:
            with self.assertRaises(ValueError):
                api.Merchant.edit(None, price, stock, fee, lead)
        for timeout in (float("nan"), float("inf"), -1, 31, True, "1"):
            with self.assertRaises(ValueError):
                api.Merchant.notice(None, timeout)

    def test_tamper_rejected_after_archive_check(self):
        for path, value in [
            (("steps", 1, "note", "version"), 0),
            (("steps", 2, "again", "status"), 400),
            (("steps", 3, "cold", "amount"), 110000),
            (("steps", 4, "read", "html"), "100000"),
            (("steps", 5, "cold", "amount"), 0),
            (("steps", 6, "read", "stock"), True),
            (("steps", 7, "edit", "version"), 7),
            (("steps", 9, "edit", "fee"), 0),
            (("steps", 10, "left"), {}),
            (("race", "steps", 0, "oracle", "amount"), 100000),
            (("race", "steps", 1, "checks", 0, "version"), None),
            (("race", "steps", 2, "checks", 0, "begin"), 1),
        ]:
            with self.subTest(path=path):
                doc = cursor = copy.deepcopy(self.doc)
                for key in path[:-1]:
                    cursor = cursor[key]
                cursor[path[-1]] = value
                with self.assertRaises(ValueError):
                    study.audit(doc)

    def test_default_module_does_not_require_live_woo(self):
        result = subprocess.check_output(
            [sys.executable, "-B", "-S", "-m", "optional.catch_renew_dropgate_woo"],
            cwd=api.ROOT,
        )
        self.assertEqual(json.loads(result), json.loads(json.dumps(self.summary)))
