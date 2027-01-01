"""Recheck public responses and recompute outcomes without starting WordPress."""

import copy
import json
import unittest

from optional import catch_beacon_woo as lab


class BeaconWoo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.FILE.read_bytes())
        cls.stats = lab.verify(cls.doc)
        cls.rows = cls.doc["rows"]

    def test_real_install_and_projection(self):
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        self.assertEqual(self.stats["revisions"], 30)
        self.assertEqual(self.stats["carts"], 112)
        self.assertEqual(self.stats["accepted"], 107)
        for i, row in enumerate(self.rows, 1):
            head, body = (part["data"] for part in row["polls"][0])
            self.assertEqual(head, lab.SCOPE | {"revision": i})
            if i in (4, 26):
                self.assertEqual(body, head | {"active": False})
                self.assertEqual(row["carts"], [])
                continue
            self.assertTrue(body["stock"])
            self.assertEqual(len(row["carts"]), 4)
            for cart in row["carts"]:
                estimate = lab.ledger.estimate(
                    body | {"public": body["active"]}, cart["qty"]
                )
                self.assertEqual(estimate, cart["total"] if cart["ok"] else None)

    def test_window_between_edit_and_publication(self):
        self.assertEqual(
            self.stats["gap"],
            {
                "unpublished": 1,
                "hold": 22,
                "campaign_only": 3,
                "repeat": 2,
                "dormant": 2,
            },
        )
        for i in (4, 7, 8, 26):
            for reply in self.rows[i - 1]["gap"]:
                self.assertEqual(reply["status"], 409)
                self.assertEqual(reply["data"], {"active": False})
        for i in (6, 20, 25):
            row = self.rows[i - 1]
            old = row["gap"][1]["data"]
            changed = row["polls"][0][1]["data"]
            fields = {k for k in old if old[k] != changed[k]}
            self.assertEqual(fields, {"campaign", "revision"})

    def test_stale_copy_and_cost(self):
        self.assertEqual(
            self.stats["old_cache"],
            {
                "comparisons": 29,
                "wrong_terms": 27,
                "revision_mismatches": 29,
                "held_only": 29,
                "recovered": 29,
            },
        )
        for n in (1, 5):
            stale = None
            plain = checked = calls = 0
            for row in self.rows:
                for head, offer in row["polls"][:n]:
                    plain += offer["bytes"]
                    checked += head["bytes"]
                    calls += 1
                    if stale is None or stale["revision"] != head["data"]["revision"]:
                        stale = offer["data"]
                        checked += offer["bytes"]
                        calls += 1
                    self.assertEqual(stale, offer["data"])
            t = self.stats["traffic"][str(n)]
            self.assertEqual(
                (plain, checked, calls),
                (t["full_bytes"], t["refresh_bytes"], t["refresh_reads"]),
            )
            self.assertEqual(checked < plain, n == 5)

    def test_separate_stock_price_and_permission_checks(self):
        checks = self.doc["checks"]
        for op in (*lab.DENIALS, "denied"):
            self.assertIs(checks[op], False)
        for op in ("private", "late"):
            for part in checks[op]:
                self.assertEqual(part["data"], {"active": False})
                self.assertEqual(part["status"], 409)
        get = lambda op: checks[op][2][1]["data"]
        self.assertFalse(get("out")["stock"])
        self.assertTrue(get("back")["stock"])
        self.assertEqual(get("cheaper")["unit"], 119000)
        self.assertEqual(get("normal")["unit"], 120000)
        self.assertNotIn("code", get("block"))
        self.assertEqual(get("enable")["revision"], 34)

    def test_reject_tampered_evidence(self):
        for path, value in [
            (("sources", "plugin"), "stale"),
            (("rows", 0, "revision"), True),
            (("rows", 1, "polls", 0, 0, "data", "revision"), 1),
            (("rows", 3, "polls", 4, 1, "data", "code"), "leaked"),
            (("rows", 6, "gap", 0, "status"), 200),
            (("rows", 2, "polls", 0, 1, "cache"), "public"),
            (("rows", 0, "polls", 0, 1, "data", "end_ms"), 0),
            (("rows", 2, "polls", 0, 1, "start"), 0),
            (("rows", 4, "carts", 0, "fee"), 1),
            (("rows", 4, "carts", 2, "total"), 1),
            (("checks", "guest"), True),
            (("checks", "private", 1, "data", "email"), "private"),
            (("checks", "late", 0, "status"), 200),
            (("summary", "old_cache", "recovered"), 30),
        ]:
            with self.subTest(path=path):
                doc = copy.deepcopy(self.doc)
                sub = doc
                for key in path[:-1]:
                    sub = sub[key]
                sub[path[-1]] = value
                with self.assertRaises(ValueError):
                    lab.verify(doc)
