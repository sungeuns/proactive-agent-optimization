import json
import unittest
from copy import deepcopy

from optional import perk_evidence as e
from optional import perk_page
from optional.perk_panel import KEYS


class TestPerkEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = e.load()
        cls.observed = json.loads(e.RESULT.read_bytes())["rows"]

    def test_offline_results(self):
        self.assertEqual(len(self.rows), 32)
        self.assertEqual(
            self.rows + e.load(e.RPATH, True), json.loads(e.SAMPLE.read_bytes())
        )
        self.assertEqual(perk_page.page(), perk_page.PAGE.read_text())
        self.assertEqual(sum(x["eligible"] for x in self.rows), 30)
        for name, values in (
            ("confirmed", [0, 12, 6, 12, 23, 23, 24, 22]),
            ("saved", [0, 12, 6, 12, 24, 24, 24, 24]),
            ("checks", [0, 24, 24, 24, 24, 24, 24, 144]),
            ("unknown", [0, 0, 1, 1, 1, 1, 0, 2]),
            ("bad", [0] * 8),
        ):
            self.assertEqual(
                [sum(x["by"][k][name] for x in self.rows[:24]) for k in KEYS], values
            )
        self.assertEqual(sum(x["by"]["html"]["mail"] for x in self.rows[:24]), 19472)
        self.assertEqual(sum(x["by"]["typed"]["mail"] for x in self.rows[:24]), 37764)

    def test_scope_cart_and_display(self):
        for x in self.observed:
            for k in KEYS:
                a = x["read"][k]
                self.assertNotIn(None, a["calls"])
                self.assertTrue(set(a["targets"]) <= set(x["local"]["allowed"]))
                self.assertNotEqual(a["decision"], "slow")
                if x["case"][0] == "revoked":
                    self.assertEqual(a["calls"], [])
                if x["receipts"][k]:
                    self.assertEqual(a["replay"], "inactive")
                self.assertEqual(self.rows[x["n"]]["by"][k]["bad"], 0)

    def test_late_changes(self):
        extra = {r["case"][0]: r["by"] for r in self.rows[24:]}
        for k in ["spent", "member", "removed"]:
            self.assertEqual(extra[k]["html"]["saved"], 0)
            self.assertEqual(extra[k]["retry"]["saved"], 1)
            self.assertEqual(extra[k]["retry"]["checks"], 2)
        self.assertEqual(extra["added"]["retry"]["checks"], 0)
        self.assertEqual(extra["added"]["all"]["saved"], 1)
        self.assertEqual(extra["deny"]["all"]["checks"], 3)

    def test_tamper(self):
        for path, value in (
            (("read", "typed", "body"), "wrong"),
            (("control", 0, "quote", "total"), 90000),
            (("read", "html", "calls", 0, "code"), "perk02"),
            (("sent", "first", 4), 9),
            (("local", "ceiling"), 99999),
            (("notice", "shipping"), 0),
            (("receipts", "all", "code"), "perk02"),
            (("read", "retry", "replay"), "recorded"),
            (("screens", "html", "score", "confirmed"), False),
            (("orders",), 1),
        ):
            row = deepcopy(self.observed[0])
            obj = row
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
            with self.assertRaises(ValueError):
                e.audit(row, 0)

    def test_separate_refresh(self):
        rows = e.load(e.RPATH, True)
        self.assertEqual(len(rows), 12)
        self.assertEqual(sum(x["eligible"] for x in rows), 6)
        for k, checks, ok in (
            ("latest", 6, 6),
            ("latest_json", 6, 6),
            ("html", 3, 0),
            ("typed", 3, 0),
            ("retry", 6, 3),
            ("all", 54, 6),
        ):
            self.assertEqual(sum(x["by"][k]["checks"] for x in rows), checks)
            self.assertEqual(sum(x["by"][k]["confirmed"] for x in rows), ok)
        for x in rows:
            for v in x["by"].values():
                self.assertEqual(v["bad"] + v["unknown"], 0)
                if x["case"][0] == "revoked":
                    self.assertEqual(v["checks"], 0)
        first = json.loads(e.RPATH.read_bytes())["rows"][0]
        for field in ("start", "notice"):
            m = deepcopy(first)
            m["refresh"][field] = 0 if field == "start" else m["notice"]
            with self.assertRaises(ValueError):
                e.audit(m, 0, True)
